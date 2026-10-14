# [TEMPLATE:FILE id=01M3MCQNXA27M9DER7GADQ7NRH]
"""Redaction at the log SINK -- the one filter every disk-writing log path passes through.

Ruled 2026-09-22 (owner; design: .claude-tooling/design/disk-logging-redaction-v0.1.md in
the template's source repo): every logging module, layer and pipeline that writes to disk
redacts on write, ON BY DEFAULT, and records WHAT was redacted -- the rule that fired, the
field it was in, the value's length -- never the value itself.

WHY AT THE SINK AND NOT AT THE CALL SITES: a filter installed where records meet the file
covers every module that logs, including modules written later by people who never read the
design. Per-call-site scrubbing is the design that fails, because it depends on every future
author remembering. Do not add scrubbing at call sites to "help"; add a rule to the scanner.

Measured before this existed (2026-09-22): the unified application log wrote every DEBUG
line from every source, the client log and the tool call log wrote tool arguments verbatim
(`include_args` defaults True), the installer and uninstaller wrote everything they logged,
and no redaction of any kind existed on any of those paths.

What each sink installs:

    loguru sinks (logging_setup.py, client_logger.py)
        ``LogRedactor.redact_loguru_record`` -- as the global PATCHER, so a sink anyone adds
        later is covered, AND as each file sink's FILTER, so replacing the patcher does not
        silently switch it off. A record is scanned once: the first pass marks it.
    the tool call log (tool_call_logger.py)
        ``LogRedactor.redact_mapping`` on the entry, at the one method that writes the file.
    stdlib ``logging`` handlers (scripts/installer/_core.py, scripts/uninstaller.py)
        ``RedactingFilter`` on the FileHandler.

What a redaction looks like on disk:

    text     ``<<REDACTED:{rule}:len={length}>>`` in place of the matched span
    record   ``"redactions": [{"rule": ..., "field": ..., "length": ...}]`` beside it

``contains_redaction_placeholder`` in the scanner recognises the placeholder, so a reader can
tell redacted text from raw text. ``reveal_edges`` (default 0, off) adds the first and last N
characters to the metadata -- enough to recognise WHICH credential leaked, and only for a
value at least four times that long, so the edges never reveal a meaningful fraction of it.

FAILS LOUD, NEVER CLEAN. The detector is the adopter's copy of ``content_scanner.py`` (the
Style G REDIRECT shim at ``security/common/content_scanner.py`` names the canonical file). If
it cannot be imported, or if it imports but does not redact a planted secret, construction
raises ``RedactionUnavailable`` naming what is missing and the fix. The scanner's seed-phrase
rule once imported a wordlist that was absent in the service's own environment: the import
resolved, the rule matched nothing, and every seed phrase was logged as clean. That is why the
check here EXERCISES the detector against planted values instead of trusting that it imported
(``LogRedactor.self_test``), and why a missing detector raises instead of degrading to
"nothing found". A degraded log is a failed server (ruled 2026-09-23). Before refusing, each
sink appends ONE ``REDACTION_UNAVAILABLE`` event (``record_unavailable``) to the file it would
have written, naming what is missing and where it was expected -- so the log says why it is empty.
The server's startup readiness gate (infrastructure/server_entry.py) runs
``verify_redaction_chain`` and ``verify_log_sinks`` as core checks, so the WHOLE SERVER refuses
to start, before it serves, when either fails.

STDLIB-ONLY AT IMPORT, deliberately: the installer and uninstaller load this module BY PATH
before the package is installed, exactly as they load the values module. The one third-party
import, the reveal buffer's cipher (``cryptography``), happens only when a buffer is enabled,
and the redaction path never touches it.

Raw file writes that never pass through a logger ("the bypass paths"): crash.log text from
infrastructure/server_entry.py is redacted with ``LogRedactor.redact_text`` before it is
written (the dispatcher's watchdog line carries no payload). Captured stderr
(lifecycle/bootstrap_daemon.py) is redacted the same way, line by line, by the reader thread
that copies the server's stderr to its file.

THE REVEAL BUFFER (``RevealBuffer``; ruled 2026-09-22): a bounded, short-lived RAW copy of
what the sinks wrote redacted, for development (temporary keys, fake accounts) and for
debugging the detector itself. It is an ADDITIONAL copy, never instead of redaction: every
string still goes through ``redact_text`` and reaches its sink redacted; with a buffer
enabled, the raw string and the redactions found in it are also appended to the buffer.
Development and deployment differ by ONE setting, ``reveal_buffer.retention_minutes`` in
config.json, not by a code path, so the redaction path runs everywhere:

    "reveal_buffer": {"retention_minutes": 60, "max_bytes": 8388608}

FAIL SAFE: absent, unreadable or invalid configuration means NO buffer, and 0 keeps nothing
-- segments an earlier enabled run left behind are deleted. Only a positive retention, at
most ``REVEAL_MAX_RETENTION_MINUTES``, turns it on. When on it lives in
``<logs dir>/reveal-buffer/``, owner-only (0o700 directory, 0o600 files where the platform
has POSIX modes; on Windows, which has no ACL call in the standard library, an enabled
buffer outside the user's own profile -- a service's ProgramData -- refuses), holds at most
``max_bytes`` and drops entries past the retention. The
readiness gate's log-sinks check runs ``verify_reveal_buffer``, so an enabled buffer that
cannot write, is readable by others or exceeds its bound refuses startup rather than
silently recording nothing. ``RevealBuffer.entries`` is the read API; ``export_reveal_buffer``
(redacted unless revealed) and ``rescan_reveal_buffer`` are its sanctioned readers.

ENCRYPTED (ruled 2026-09-23: a standard, well-reviewed crypto library -- ``cryptography``'s
Fernet, authenticated AES with an HMAC tag). Every entry is sealed before it reaches disk.
The keys live OUTSIDE the logs tree, in ``<data dir>/reveal-keys/`` (owner-only), so a reader
of the logs directory finds only ciphertext. A key seals for one segment slice and is deleted
once every entry it could have sealed is past the retention: deleting the key is what makes
an expired copy -- a backup, an undeleted file -- unreadable for good. Keys are files, not
process memory, because the re-scan over retained entries is worth most after a restart (an
improved ruleset arrives by restarting). Turning the buffer off deletes the keys with the
segments. ``cryptography`` absent with the buffer enabled: NO buffer is written (never a
plaintext one) and ``verify_reveal_buffer`` refuses startup, naming the package.
``content_scanner.py`` must never import it: the detector stays standard-library-only.
"""

from __future__ import annotations

import datetime
import importlib
import json
import logging
import os
import pathlib
import re
import stat
import threading
import time
from typing import Any, Callable, Iterator, Optional

# The placeholder written in place of a secret. Kept inside the scanner's own placeholder
# grammar (`<<REDACTED(?::[^>]*)?>>`) so `contains_redaction_placeholder` recognises it.
PLACEHOLDER = "<<REDACTED:{rule}:len={length}>>"

# The key under which a record's redaction metadata is written (loguru `extra`, the tool call
# log entry, a stdlib LogRecord attribute).
REDACTIONS_KEY = "redactions"

# Set on a record once it has been scanned, so the patcher and the sink filter do not scan it
# twice. A loguru record serializes only named keys, so this marker never reaches the file.
_SCANNED = "_redaction_scanned"

# Containers deeper than this are scanned as their string form rather than walked: a log
# argument nested this deep is not structure anyone reads field by field, and walking an
# unbounded structure on every DEBUG line is the cost this module must not impose.
_MAX_DEPTH = 6

# Where the adopter's detector lives, relative to the package root, in the order tried. The
# first is the one layout rule (the shim sits at server/security/common/); the second is the
# path the shim's own WHEN-COPYING directive names.
_SCANNER_MODULES = (".security.common.content_scanner", ".security.content_scanner")

_CANONICAL_SCANNER = "components/runtime/resources/claude-runtime/scripts/content_scanner.py"


# Six alphabetic tokens in a row, separated by anything: the shortest text the scanner's
# seed-phrase rule can match (its minimum run is six BIP-39 words; tokens are [a-zA-Z]+).
_SIX_WORDS = re.compile(r"[A-Za-z]+(?:[^A-Za-z]+[A-Za-z]+){5}")

_LEADING_FLAGS = re.compile(r"^\(\?([aiLmsux]+)\)")


def _combine(patterns) -> Optional["re.Pattern[str]"]:
    """One alternation that matches wherever ANY of ``patterns`` matches, or None.

    A leading global flag group (``(?i)...``) is rewritten as a scoped one, since global
    flags are only legal at the very start of the combined pattern. MULTILINE keeps
    ``^``/``$`` meaning what they mean to the scanner, which applies rules line by line.
    Returns None when the set will not combine; the caller then always scans in full.
    """
    parts = []
    for pattern in patterns:
        flags = _LEADING_FLAGS.match(pattern)
        if flags:
            pattern = "(?{0}:{1})".format(flags.group(1), pattern[flags.end():])
        parts.append("(?:{0})".format(pattern))
    if not parts:
        return None
    try:
        return re.compile("|".join(parts), re.MULTILINE)
    except re.error:
        return None


class RedactionUnavailable(RuntimeError):
    """Redaction cannot run. Raised at construction, so the process refuses to start.

    ``missing`` names what is absent or broken and ``expected`` where it was looked for --
    the two facts ``record_unavailable`` writes, and nothing else from the message.
    """

    def __init__(self, message: str, *, missing: str = "content scanner", expected: str = "") -> None:
        super().__init__(message)
        self.missing = missing
        self.expected = expected


class LogRedactor:
    """Scans log content with the adopter's content scanner and redacts what it finds.

    Args:
        scanner_module: the imported ``content_scanner`` module.
        reveal_edges: characters of each end of a redacted value to keep in the METADATA
            (never in the text). 0, the default, keeps none.
        rules: scanner rules; the scanner's defaults when omitted.
    """

    def __init__(
        self,
        scanner_module: Any,
        *,
        reveal_edges: int = 0,
        rules: Optional[list] = None,
    ) -> None:
        self._scanner_location = str(
            getattr(scanner_module, "__file__", None) or getattr(scanner_module, "__name__", "?"))
        self._scanner_module = scanner_module
        try:
            rule_set = rules if rules is not None else scanner_module.default_content_scan_rules()
            self._scanner = scanner_module.ContentScanner(rule_set)
        except Exception as exc:  # a scanner that cannot be built cannot be trusted
            raise RedactionUnavailable(
                "log redaction cannot start: the content scanner failed to construct "
                "({0}: {1}). Nothing will be logged to disk unredacted, so the logging "
                "chain refuses to start instead.".format(type(exc).__name__, exc),
                missing="a constructible content scanner ({0})".format(type(exc).__name__),
                expected=self._scanner_location,
            ) from exc
        self._reveal_edges = max(0, int(reveal_edges))
        self._any_rule = _combine(r.pattern for r in rule_set if r.action != "allow")
        self._mnemonic_spans = getattr(scanner_module, "find_mnemonic_spans", None)
        # The raw copy, when one is enabled (``get_redactor`` sets it from configuration).
        # None -- the default and the deployment setting -- writes nothing raw anywhere.
        self.reveal_buffer: Optional["RevealBuffer"] = None

    def _may_match(self, text: str) -> bool:
        """False ONLY when the full scan would certainly find nothing; True otherwise.

        The full scan runs every rule line by line and costs ~15 us per string even on a
        12-character request id -- measured at +265% on every JSONL line when it ran
        unconditionally. This asks the same questions at C speed first: one search for ANY
        deny rule (the rules combined as one alternation, so a match by any of them anywhere
        is found), and the scanner's own seed-phrase span finder, reached only when the text
        holds six words -- the scanner's minimum run. Neither can say "clean" where the full
        scan would redact; a rule set that will not combine disables this and scans in full.
        """
        if self._any_rule is None or self._mnemonic_spans is None:
            return True
        if self._any_rule.search(text):
            return True
        if not _SIX_WORDS.search(text):
            return False
        return any(self._mnemonic_spans(line) for line in text.splitlines())

    # ------------------------------------------------------------------ text

    def redact_text(self, text: str, field: str = "message", *, key: str = "") -> tuple[str, list[dict]]:
        """Return ``(redacted_text, metadata)``; the text is returned unchanged when clean.

        ``key`` is the name the value was stored under. It is scanned WITH the value, as
        ``key=value``, because the assignment rules (password, api key, aws secret) match a
        name and a value together -- ``{"password": "hunter2hunter2"}`` holds no match in the
        value alone. Only the part of a match that falls inside the value is replaced.

        With a reveal buffer enabled, the RAW text and the redactions found in it are also
        appended there -- after redacting, so the buffer is an additional copy and the
        returned text is the same either way.
        """
        out, meta = self._redact_text(text, field, key=key)
        if self.reveal_buffer is not None and text:
            self._reveal(text, field, key, meta)
        return out, meta

    def _reveal(self, text: str, field: str, key: str, meta: list) -> None:
        """Append the raw copy. Never raises: the redacted log is the record; this is extra."""
        buffer = self.reveal_buffer
        entry = {"t": buffer.now(), "field": field, "text": text, "redactions": meta}
        if key:
            entry["key"] = key
        try:
            buffer.write(entry)
        except Exception as exc:
            buffer.note_failure(exc)

    def _redact_text(self, text: str, field: str = "message", *, key: str = "") -> tuple[str, list[dict]]:
        """``redact_text`` without the raw copy (self-tests, and keys scanned apart)."""
        if not text:
            return text, []
        prefix = "{0}=".format(key) if key else ""
        probe = prefix + text
        if not self._may_match(probe):
            return text, []
        # The scanner raises when its own detection is broken (the bundled seed-phrase
        # wordlist refuses to load corrupt). That is allowed to propagate: failing the log
        # call is loud, and reporting the line clean is the failure this module exists for.
        _, entries = self._scanner.redact(probe)
        if not entries:
            return text, []

        # The scanner reports spans per line; rebuild absolute offsets from the same line
        # split (keepends=True splits at the same boundaries, so indices agree) and keep the
        # original line endings, which the scanner's own output normalises.
        line_starts = []
        pos = 0
        for line in probe.splitlines(keepends=True):
            line_starts.append(pos)
            pos += len(line)
        offset = len(prefix)
        spans = []
        for entry in entries:
            base = line_starts[entry.line - 1]
            start = max(base + entry.col_start - offset, 0)
            end = base + entry.col_end - offset
            if end > start:
                spans.append((start, end, entry.rule_name))
        if not spans:
            return text, []  # the match lay wholly inside the key; the key is scanned apart

        spans.sort()
        merged: list[list] = []
        for start, end, rule in spans:
            if merged and start < merged[-1][1]:
                merged[-1][1] = max(merged[-1][1], end)
            else:
                merged.append([start, end, rule])

        meta: list[dict] = []
        out = text
        for start, end, rule in reversed(merged):
            value = text[start:end]
            item = {"rule": rule, "field": field, "length": len(value)}
            edges = self._reveal_edges
            if edges and len(value) >= 4 * edges:
                item["first"] = value[:edges]
                item["last"] = value[-edges:]
            meta.append(item)
            out = out[:start] + PLACEHOLDER.format(rule=rule, length=len(value)) + out[end:]
        meta.reverse()
        return out, meta

    # ------------------------------------------------------------ structures

    def redact_value(self, value: Any, field: str, *, key: str = "", _depth: int = 0) -> tuple[Any, list[dict]]:
        """Redact any loggable value. Copy-on-write: a clean value is returned AS-IS.

        Never mutates its argument -- a log record's extras are often the caller's live
        objects (a tool's own arguments dict), and redacting the log must not rewrite them.
        """
        if isinstance(value, str):
            return self.redact_text(value, field, key=key)
        if value is None or isinstance(value, (bool, int, float)):
            return value, []
        if _depth < _MAX_DEPTH:
            if isinstance(value, dict):
                return self.redact_mapping(value, field, _depth=_depth + 1)
            if isinstance(value, (list, tuple)):
                meta: list[dict] = []
                items = []
                changed = False
                for index, item in enumerate(value):
                    new, found = self.redact_value(
                        item, "{0}[{1}]".format(field, index), key=key, _depth=_depth + 1)
                    items.append(new)
                    if found:
                        changed = True
                        meta.extend(found)
                if not changed:
                    return value, []
                return (tuple(items) if isinstance(value, tuple) else items), meta
        # Anything else reaches the file as its string form (loguru and json both serialize
        # with default=str), so that form is what is scanned. A clean object is left intact.
        try:
            text = value.decode("utf-8", "replace") if isinstance(value, bytes) else str(value)
        except Exception:
            return value, []
        new, meta = self.redact_text(text, field, key=key)
        return (new, meta) if meta else (value, [])

    def redact_mapping(self, mapping: dict, field: str = "", *, _depth: int = 0) -> tuple[dict, list[dict]]:
        """Redact every key and value of a mapping; ``field`` prefixes the reported names."""
        meta: list[dict] = []
        out: Optional[dict] = None
        for index, (k, v) in enumerate(mapping.items()):
            name = str(k)
            path = "{0}.{1}".format(field, name) if field else name
            new_v, found_v = self.redact_value(v, path, key=name, _depth=_depth)
            # A key is scanned apart without a raw copy of its own -- its value's copy names
            # it -- unless the key itself held a secret.
            new_k, found_k = (self._redact_text(k, path + "<key>") if isinstance(k, str) else (k, []))
            if found_k and self.reveal_buffer is not None:
                self._reveal(k, path + "<key>", "", found_k)
            if found_v or found_k:
                if out is None:
                    out = dict(list(mapping.items())[:index])
                meta.extend(found_k)
                meta.extend(found_v)
            if out is not None:
                out[new_k] = new_v
        return (mapping, []) if out is None else (out, meta)

    # --------------------------------------------------------------- loguru

    def redact_loguru_record(self, record: dict) -> bool:
        """Redact a loguru record in place; always returns True (usable as a sink filter).

        Covers everything the JSONL file serializes from a record's content: the message,
        every ``extra`` field, and the exception's value (with its cause/context chain and
        notes), which is also what the traceback text ends with. Idempotent.
        """
        if record.get(_SCANNED):
            return True
        record[_SCANNED] = True

        meta: list[dict] = []
        message, found = self.redact_text(record["message"], "message")
        if found:
            record["message"] = message
            meta.extend(found)

        extra = record["extra"]
        earlier = extra.get(REDACTIONS_KEY)
        new_extra, found = self.redact_mapping(
            {k: v for k, v in extra.items() if k != REDACTIONS_KEY}, "extra")
        if found:
            # Rebuilt rather than updated: a redacted KEY must replace the raw one, not sit
            # beside it. The dict itself is kept, since loguru and the sinks hold it.
            extra.clear()
            extra.update(new_extra)
            if earlier is not None:
                extra[REDACTIONS_KEY] = earlier
            meta.extend(found)

        exception = record.get("exception")
        if exception is not None and exception.value is not None:
            new_value = self._redact_exception(exception.value, meta, 0)
            if new_value is not exception.value:
                record["exception"] = type(exception)(exception.type, new_value, exception.traceback)

        if meta:
            extra[REDACTIONS_KEY] = list(extra.get(REDACTIONS_KEY) or []) + meta
        return True

    def loguru_filter(self, inner=None):
        """A loguru ``filter=`` callable: redact, then apply ``inner`` if given."""
        def _filter(record: dict) -> bool:
            if inner is not None and not inner(record):
                return False
            return self.redact_loguru_record(record)
        return _filter

    def _redact_exception(self, exc: BaseException, meta: list, depth: int) -> BaseException:
        """A stand-in for ``exc`` whose text is redacted, or ``exc`` itself when clean.

        The stand-in carries the original's name, module, traceback and chain, so the
        traceback a sink renders reads the same apart from the redacted text. The original
        exception object is never modified -- the caller may still be handling it.
        """
        if depth > _MAX_DEPTH:
            return exc
        try:
            text = str(exc)
        except Exception:
            text = ""
        new_text, found = self.redact_text(text, "exception")
        cause = exc.__cause__
        context = exc.__context__
        new_cause = self._redact_exception(cause, meta, depth + 1) if cause is not None else None
        if context is None:
            new_context = None
        elif context is cause:
            new_context = new_cause
        else:
            new_context = self._redact_exception(context, meta, depth + 1)
        notes = getattr(exc, "__notes__", None)
        new_notes = None
        if notes:
            new_notes = []
            for note in notes:
                red, note_found = self.redact_text(str(note), "exception.note")
                new_notes.append(red)
                found = found + note_found
        if not found and new_cause is cause and new_context is context:
            return exc
        meta.extend(found)
        original = type(exc)
        stand_in_type = type(original.__name__, (Exception,), {
            "__module__": original.__module__,
            "__qualname__": original.__qualname__,
        })
        stand_in = stand_in_type(new_text)
        stand_in.__traceback__ = exc.__traceback__
        stand_in.__cause__ = new_cause
        stand_in.__context__ = new_context
        stand_in.__suppress_context__ = exc.__suppress_context__
        if new_notes is not None:
            stand_in.__notes__ = new_notes
        return stand_in

    # ---------------------------------------------------------- self-test

    def self_test(self) -> None:
        """Prove redaction works by EXERCISING it; raise ``RedactionUnavailable`` if not.

        An import that resolves proves nothing -- the seed-phrase rule imported fine and
        matched nothing. So a planted value per risk class goes through the same path a log
        line does, and must come back redacted; and a plain line must come back untouched,
        because a filter that eats ordinary log content is broken too.
        """
        # Synthetic values, stored in parts so no contiguous credential-shaped string sits in
        # this file: the published BIP-39 all-zeros test vector (a public constant, worthless
        # as a wallet) and AWS's own documentation example key id.
        planted = (
            ("bip39-mnemonic", "seed: " + " ".join(["abandon"] * 11 + ["about"]), "abandon abandon"),
            ("aws-access-key-id", "key " + "AKIA" + "IOSFODNN7" + "EXAMPLE", "IOSFODNN7"),
        )
        for rule, line, secret_part in planted:
            try:
                out, meta = self._redact_text(line, "self-test")
            except Exception as exc:
                raise RedactionUnavailable(
                    "log redaction self-test failed: the {0} rule raised {1}: {2}".format(
                        rule, type(exc).__name__, exc),
                    missing="a working {0} rule ({1})".format(rule, type(exc).__name__),
                    expected=self._scanner_location) from exc
            if secret_part in out or rule not in {m["rule"] for m in meta}:
                raise RedactionUnavailable(
                    "log redaction self-test failed: a planted {0} value was NOT redacted "
                    "(got {1!r}). The detector imported but does not detect -- the exact "
                    "failure that once logged every seed phrase as clean. Replace the "
                    "project's content_scanner.py with the canonical copy ({2}).".format(
                        rule, out, _CANONICAL_SCANNER),
                    missing="detection by the {0} rule".format(rule),
                    expected=self._scanner_location)
        plain = "tool call completed in 12 ms with status ok"
        out, meta = self._redact_text(plain, "self-test")
        if out != plain or meta:
            raise RedactionUnavailable(
                "log redaction self-test failed: an ordinary line was altered "
                "({0!r} -> {1!r}); the rules would eat real log content.".format(plain, out),
                missing="a scanner that leaves ordinary lines untouched",
                expected=self._scanner_location)


class RedactingFilter(logging.Filter):
    """A stdlib ``logging.Filter`` that redacts a record before its handler writes it.

    Attach it to the HANDLER (the sink), not to a logger, so records that propagate in from
    child loggers are covered too. Redacts the formatted message, the formatted exception
    and stack text, and any ``extra=`` attributes; writes the metadata to
    ``record.redactions``. Never drops a record.
    """

    # Attributes every LogRecord has; anything else arrived through ``extra=``.
    _STANDARD = frozenset(vars(logging.LogRecord("", 0, "", 0, "", None, None))) | {
        "message", "asctime", REDACTIONS_KEY, _SCANNED, "taskName"}

    def __init__(self, redactor: LogRedactor) -> None:
        super().__init__()
        self._redactor = redactor

    def filter(self, record: logging.LogRecord) -> bool:
        if getattr(record, _SCANNED, False):
            return True
        setattr(record, _SCANNED, True)
        redact = self._redactor.redact_text
        meta: list[dict] = []

        try:
            message = record.getMessage()
        except Exception:
            message = str(record.msg)
        new, found = redact(message, "message")
        if found:
            record.msg, record.args = new, None
            meta.extend(found)

        if record.exc_info and not record.exc_text:
            record.exc_text = logging.Formatter().formatException(record.exc_info)
        if record.exc_text:
            new, found = redact(record.exc_text, "exception")
            if found:
                record.exc_text = new
                meta.extend(found)
        if record.stack_info:
            new, found = redact(record.stack_info, "stack")
            if found:
                record.stack_info = new
                meta.extend(found)

        for name in [n for n in vars(record) if n not in self._STANDARD]:
            new, found = self._redactor.redact_value(getattr(record, name), name, key=name)
            if found:
                setattr(record, name, new)
                meta.extend(found)

        if meta:
            record.redactions = meta
        return True


# ---------------------------------------------------------------------------
# Construction
# ---------------------------------------------------------------------------

_redactor: Optional[LogRedactor] = None


def load_redactor(scanner_module: Any = None, *, reveal_edges: int = 0) -> LogRedactor:
    """Build a redactor and PROVE it works; raise ``RedactionUnavailable`` otherwise.

    ``scanner_module`` defaults to the package's own ``content_scanner``. Scripts that load
    this file by path (no package) pass the scanner module they loaded the same way.
    """
    if scanner_module is None:
        scanner_module = _import_scanner()
    redactor = LogRedactor(scanner_module, reveal_edges=reveal_edges)
    redactor.self_test()
    return redactor


def get_redactor() -> LogRedactor:
    """The process-wide redactor, built and self-tested on first use.

    Call it at STARTUP (setup_logging and every logger constructor do), so a missing or
    broken detector stops the process before it serves, not on the first log line hours
    later in whichever caller happens to touch it. Carries the configured reveal buffer
    (``get_reveal_buffer``): None unless the configuration positively enables one.
    """
    global _redactor
    if _redactor is None:
        redactor = load_redactor()
        redactor.reveal_buffer = get_reveal_buffer()
        _redactor = redactor
    return _redactor


def _import_scanner() -> Any:
    package = (__package__ or "").rpartition(".")[0]
    if not package:
        raise RedactionUnavailable(
            "log redaction cannot find the content scanner: this module was loaded outside "
            "its package, so pass the scanner module to load_redactor(scanner_module=...).",
            missing="content_scanner (module loaded outside its package)",
            expected="load_redactor(scanner_module=...)")
    failures = []
    for relative in _SCANNER_MODULES:
        try:
            return importlib.import_module(relative, package)
        except ModuleNotFoundError as exc:
            failures.append("{0}{1} ({2})".format(package, relative, exc))
        except Exception as exc:
            raise RedactionUnavailable(
                "log redaction cannot start: {0}{1} failed to import ({2}: {3})".format(
                    package, relative, type(exc).__name__, exc),
                missing="an importable content_scanner ({0})".format(type(exc).__name__),
                expected=package + relative) from exc
    raise RedactionUnavailable(
        "log redaction cannot start: no content scanner found (tried {0}). Every log sink "
        "redacts through it, so the process refuses to start rather than write secrets to "
        "disk. Fix: copy the canonical scanner ({1}) to security/common/content_scanner.py "
        "in this package -- the REDIRECT shim at that path in the daemon-service template "
        "names it.".format("; ".join(failures), _CANONICAL_SCANNER),
        missing="content_scanner",
        expected="; ".join(package + relative for relative in _SCANNER_MODULES))


# ---------------------------------------------------------------------------
# Startup self-test of the whole chain (the readiness gate's logging checks)
# ---------------------------------------------------------------------------

class LogSinkUnwritable(RuntimeError):
    """A log sink directory cannot be written; ``sinks`` names every one that failed."""

    def __init__(self, message: str, *, sinks: tuple = ()) -> None:
        super().__init__(message)
        self.sinks = sinks


def verify_redaction_chain(redactor: Optional[LogRedactor] = None) -> None:
    """EXERCISE redaction end to end at startup; raise ``RedactionUnavailable`` if it fails.

    Run by infrastructure/server_entry.py's readiness gate before the server serves (a
    degraded log is a failed server, ruled 2026-09-23). Every time, not only on first use:
    the cached redactor's self-test ran once, possibly long ago, so a planted value goes
    through it again, and its placeholder must be recognised by the scanner's own
    ``contains_redaction_placeholder`` -- the reader's proof that a line was redacted.
    """
    redactor = redactor or get_redactor()
    redactor.self_test()
    detects = getattr(redactor._scanner_module, "contains_redaction_placeholder", None)
    secret = "AKIA" + "IOSFODNN7" + "EXAMPLE"       # AWS's documentation example key id
    out, _ = redactor._redact_text("startup self-test key " + secret, "startup-self-test")
    if detects is None or not detects(out):
        raise RedactionUnavailable(
            "log redaction self-test failed: the content scanner does not recognise the "
            "redaction placeholder in {0!r}, so a reader cannot tell redacted text from raw. "
            "Replace the project's content_scanner.py with the canonical copy ({1}).".format(
                out, _CANONICAL_SCANNER),
            missing="contains_redaction_placeholder recognising {0}".format(PLACEHOLDER),
            expected=redactor._scanner_location)


def verify_log_sinks(sink_dirs) -> None:
    """Prove each log directory takes a write; raise ``LogSinkUnwritable`` naming EVERY failure.

    Creates the directory if absent (as the sinks do), writes a payload-free probe file,
    reads it back and removes it. Every directory is tried before raising, so one restart
    surfaces every unwritable sink. A sink that cannot be written is a logging chain that
    cannot come up.
    """
    import os
    import tempfile

    line = "log sink self-test\n"
    failures = []
    seen = set()
    for directory in sink_dirs:
        directory = pathlib.Path(directory)
        if str(directory) in seen:
            continue
        seen.add(str(directory))
        probe = None
        try:
            directory.mkdir(parents=True, exist_ok=True)
            handle, probe = tempfile.mkstemp(prefix=".log-sink-self-test-", dir=str(directory))
            with os.fdopen(handle, "w", encoding="utf-8") as out:
                out.write(line)
            with open(probe, encoding="utf-8") as back:
                if back.read() != line:
                    raise OSError("the probe read back differently from what was written")
        except Exception as exc:
            failures.append("{0} ({1}: {2})".format(directory, type(exc).__name__, exc))
        finally:
            if probe is not None:
                try:
                    os.unlink(probe)
                except OSError:
                    pass
    if failures:
        raise LogSinkUnwritable(
            "{0} log sink(s) cannot be written: {1}".format(len(failures), "; ".join(failures)),
            sinks=tuple(failures))


# ---------------------------------------------------------------------------
# The diagnostic event: why the log is empty
# ---------------------------------------------------------------------------

# The one fixed identifier written when redaction is unavailable, so the refusal can be
# grepped and alerted on. The scripts (installer/_core.py, uninstaller.py) write the same
# text line themselves: they must say it even when THIS file is the one that is missing.
UNAVAILABLE_EVENT = "REDACTION_UNAVAILABLE"


def unavailable_message(missing: str, expected: str) -> str:
    """The event's one line of text: the identifier, what is missing, where it was expected."""
    return "{0} missing={1} expected={2}".format(UNAVAILABLE_EVENT, missing, expected or "?")


def record_unavailable(path: Any, error: RedactionUnavailable, *, form: str = "json") -> None:
    """Append the diagnostic event to ``path``, BEFORE the caller re-raises ``error``.

    Written unredacted, and safe to be: it carries no payload of its own -- no record, no
    argument, no exception text, no environment -- only ``error.missing`` and
    ``error.expected``, which name a component and a location. ``form`` is ``"json"`` (one
    object that ``logs`` reads like any record) or ``"text"`` (the scripts' line format).
    Never raises: a diagnostic that cannot be written must not replace the refusal.
    """
    now = datetime.datetime.now(datetime.timezone.utc)
    missing = getattr(error, "missing", "content scanner")
    expected = getattr(error, "expected", "")
    message = unavailable_message(missing, expected)
    if form == "text":
        line = "{0} | CRITICAL | {1}".format(now.strftime("%Y-%m-%d %H:%M:%S"), message)
    else:
        line = json.dumps({
            "time": {"repr": now.isoformat(), "timestamp": now.timestamp()},
            "level": {"name": "CRITICAL", "no": 50},
            "name": __name__,
            "message": message,
            "event": UNAVAILABLE_EVENT,
            "missing": missing,
            "expected": expected,
        })
    try:
        target = pathlib.Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        with open(target, "a", encoding="utf-8") as handle:
            handle.write(line + "\n")
    except Exception:
        pass


# ---------------------------------------------------------------------------
# The reveal buffer: a bounded RAW copy, for development and for debugging the detector
# ---------------------------------------------------------------------------

# Bounds on what configuration may ask for. Past them the configuration is INVALID, and an
# invalid configuration means no buffer: the buffer is meant to be small and short-lived.
REVEAL_MAX_RETENTION_MINUTES = 24 * 60
REVEAL_DEFAULT_MAX_BYTES = 8 * 1024 * 1024
REVEAL_MAX_BYTES = 64 * 1024 * 1024

# The process-wide buffer's directory, under the logs directory.
REVEAL_DIRNAME = "reveal-buffer"

_REVEAL_KEYS = frozenset({"retention_minutes", "max_bytes"})

# One segment file per writing process per time slice: reveal-<start ms>-<pid>.jsonl
_SEGMENT = re.compile(r"^reveal-(\d+)-(\d+)\.jsonl$")

# The process-wide buffer's keys, under the DATA directory (outside the logs tree).
REVEAL_KEY_DIRNAME = "reveal-keys"

# One key file per writing process per slice it sealed in: reveal-key-<start ms>-<pid>
_KEY = re.compile(r"^reveal-key-(\d+)-(\d+)$")

# The cipher's package, named in the refusal when it is absent.
REVEAL_CIPHER_PACKAGE = "cryptography"

_POSIX_MODES = os.name != "nt"


class RevealBufferUnavailable(RuntimeError):
    """An ENABLED reveal buffer cannot work; ``problems`` names every failure."""

    def __init__(self, message: str, *, problems: tuple = ()) -> None:
        super().__init__(message)
        self.problems = problems


def _load_cipher() -> tuple:
    """``(Fernet, InvalidToken)`` from ``cryptography``, or ``RevealBufferUnavailable``.

    Imported here and nowhere else, so nothing but an ENABLED buffer needs the package.
    """
    try:
        from cryptography.fernet import Fernet, InvalidToken
    except Exception as exc:
        problem = "the {0} package cannot be imported ({1}: {2}); install it in the server's " \
                  "environment -- the buffer encrypts every entry and never writes one in the " \
                  "clear".format(REVEAL_CIPHER_PACKAGE, type(exc).__name__, exc)
        raise RevealBufferUnavailable(
            "the reveal buffer is enabled but cannot encrypt: " + problem,
            problems=(problem,)) from exc
    return Fernet, InvalidToken


def _outside_user_profile(directories) -> list:
    """Windows: a problem for each directory not inside the running account's own profile.

    The standard library cannot set an ACL, so on Windows the buffer is only as private as the
    ACL its directory inherits: owner-only under the account's profile (USERPROFILE, and
    LOCALAPPDATA beneath it), readable by the Users group under ProgramData -- where
    ``paths.get_logs_dir`` puts a LocalSystem service's logs. Ruled 2026-10-12 (decision
    01M4PZADY4FY9AP5JQWVG6C8K1): outside the profile, an enabled buffer refuses.
    """
    named, roots = [], []
    for var in ("USERPROFILE", "LOCALAPPDATA"):
        value = os.environ.get(var, "")
        if value and os.path.isabs(value):
            named.append("{0}={1}".format(var, value))
            roots.append(os.path.normcase(os.path.realpath(value)))
    problems = []
    for directory in directories:
        resolved = os.path.normcase(os.path.realpath(str(directory)))
        inside = False
        for root in roots:
            try:
                inside = os.path.commonpath([root, resolved]) == root
            except ValueError:                                  # another drive
                inside = False
            if inside:
                break
        if not inside:
            problems.append(
                "{0} is outside the user's own profile ({1}); on Windows the buffer cannot set "
                "an owner-only ACL, and a directory elsewhere -- a service's ProgramData -- is "
                "readable by every local account".format(
                    directory, ", ".join(named) or "USERPROFILE and LOCALAPPDATA are unset"))
    return problems


class RevealBuffer:
    """A bounded, short-lived RAW copy of what the log sinks wrote redacted.

    One JSON object per line -- ``{"t", "field", "text", "redactions"[, "key"]}`` -- in
    segment files under ``directory``. Each segment covers a quarter of the retention and
    holds a quarter of ``max_bytes``; whole segments are deleted once every entry in them is
    past the retention, and oldest-first while the segments would exceed ``max_bytes``. An
    entry larger than a segment is replaced by a ``{"dropped": "oversize"}`` marker.

    ``_seal`` and ``_unseal`` are the ONLY places bytes cross to and from disk: every write
    goes through the one, every read through the other. They encrypt and decrypt with
    ``cryptography``'s Fernet (a token is url-safe base64, so a sealed entry holds no newline
    and stays one line). Constructing a buffer without the package raises
    ``RevealBufferUnavailable``: there is no plaintext fallback.

    Keys: one per writing process per slice, a file ``reveal-key-<start ms>-<pid>`` in
    ``key_directory`` (owner-only). A key seals only during its slice and is deleted once
    every segment it could have sealed into is past the retention, so it outlives no entry
    and no entry outlives its readability. A token does not name its key: ``_unseal`` tries
    each key still on disk.

    Args:
        directory: where the segments live; created owner-only.
        retention_seconds: how long an entry is kept and readable (> 0).
        max_bytes: the most the segments may hold on disk together (> 0).
        clock: seconds since the epoch; injected by tests.
        key_directory: where the keys live; created owner-only. Default: a sibling of
            ``directory`` named ``<name>-keys``. The process-wide buffer keeps them under
            the data directory instead, outside the logs tree.
    """

    SEGMENTS = 4

    def __init__(
        self,
        directory: Any,
        *,
        retention_seconds: float,
        max_bytes: int = REVEAL_DEFAULT_MAX_BYTES,
        clock: Callable[[], float] = time.time,
        key_directory: Any = None,
    ) -> None:
        if not retention_seconds > 0 or not max_bytes > 0:
            raise ValueError("a reveal buffer needs a positive retention and size")
        self.directory = pathlib.Path(directory)
        self.key_directory = (pathlib.Path(key_directory) if key_directory is not None
                              else self.directory.with_name(self.directory.name + "-keys"))
        self.retention_seconds = float(retention_seconds)
        self.max_bytes = int(max_bytes)
        self._clock = clock
        self._slice = self.retention_seconds / self.SEGMENTS
        self._segment_bytes = max(self.max_bytes // self.SEGMENTS, 1)
        self._lock = threading.RLock()
        self._current: Optional[list] = None        # [path, start, size]
        if not _POSIX_MODES:
            problems = _outside_user_profile((self.directory, self.key_directory))
            if problems:
                raise RevealBufferUnavailable(
                    "the reveal buffer is enabled but cannot be kept private: "
                    + "; ".join(problems), problems=tuple(problems))
        self._fernet, self._invalid_token = _load_cipher()
        self._sealing: Optional[tuple] = None       # (start, key file name, Fernet)
        self._opening: dict = {}                    # key file name -> Fernet
        self.write_failures = 0
        self.last_error = ""
        self.unreadable = 0

    def now(self) -> float:
        return self._clock()

    # ------------------------------------------------------------- the seams

    def _seal(self, data: bytes) -> bytes:
        """THE write seam: bytes on their way to disk, encrypted with this slice's key."""
        with self._lock:
            now = self._clock()
            if self._sealing is None or now - self._sealing[0] >= self._slice:
                self._sealing = self._new_key(now)
            return self._sealing[2].encrypt(data)

    def _unseal(self, data: bytes) -> bytes:
        """THE read seam: the inverse of ``_seal``; raises when no key on disk opens ``data``."""
        with self._lock:
            for reload in (False, True):
                if reload:
                    self._load_keys()
                for fernet in list(self._opening.values()):
                    try:
                        return fernet.decrypt(data)
                    except self._invalid_token:
                        continue
        raise ValueError("no reveal-buffer key opens this entry (expired, or not sealed here)")

    # ------------------------------------------------------------------ keys

    def _new_key(self, now: float) -> tuple:
        self._ensure_directory(self.key_directory)
        key = self._fernet.generate_key()
        stamp = int(now * 1000)
        while True:
            name = "reveal-key-{0:013d}-{1}".format(stamp, os.getpid())
            try:
                fd = os.open(str(self.key_directory / name), os.O_WRONLY | os.O_CREAT
                             | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)
            except FileExistsError:
                stamp += 1
                continue
            break
        try:
            os.write(fd, key)
        finally:
            os.close(fd)
        fernet = self._fernet(key)
        self._opening[name] = fernet
        return (now, name, fernet)

    def _load_keys(self) -> None:
        """Pick up keys other processes (or an earlier run) wrote; a torn one is skipped."""
        try:
            names = os.listdir(str(self.key_directory))
        except OSError:
            return
        for name in names:
            if name in self._opening or not _KEY.match(name):
                continue
            try:
                self._opening[name] = self._fernet((self.key_directory / name).read_bytes())
            except Exception:
                continue

    def _prune_keys(self, now: float) -> None:
        """Forget and delete every key whose segments are all past the retention.

        A key seals during ``[start, start + slice)``; the last segment it can reach starts
        by the end of that slice and is deleted ``slice + retention`` after its start.
        """
        horizon = 2 * self._slice + self.retention_seconds
        try:
            on_disk = set(os.listdir(str(self.key_directory)))
        except OSError:
            on_disk = set()
        for name in on_disk | set(self._opening):
            match = _KEY.match(name)
            if not match or int(match.group(1)) / 1000.0 + horizon > now:
                continue
            if self._sealing is not None and self._sealing[1] == name:
                self._sealing = None
            self._opening.pop(name, None)
            if name in on_disk:
                try:
                    os.unlink(str(self.key_directory / name))
                except FileNotFoundError:
                    pass

    # ----------------------------------------------------------------- write

    def write(self, entry: dict) -> None:
        """Append one entry (raises on an I/O failure; ``LogRedactor`` counts it instead)."""
        line = self._seal(json.dumps(entry, ensure_ascii=False, default=str).encode("utf-8"))
        if len(line) + 1 > self._segment_bytes:
            line = self._seal(json.dumps({
                "t": entry.get("t"), "field": entry.get("field"),
                "dropped": "oversize", "bytes": len(line)}).encode("utf-8"))
        line += b"\n"
        with self._lock:
            now = self._clock()
            current = self._current
            if (current is None or now - current[1] >= self._slice
                    or current[2] + len(line) > self._segment_bytes):
                current = self._rotate(now)
            fd = os.open(str(current[0]), os.O_WRONLY | os.O_CREAT | os.O_APPEND
                         | getattr(os, "O_BINARY", 0), 0o600)
            try:
                os.write(fd, line)
            finally:
                os.close(fd)
            current[2] += len(line)

    def note_failure(self, exc: BaseException) -> None:
        self.write_failures += 1
        self.last_error = "{0}: {1}".format(type(exc).__name__, exc)

    def _rotate(self, now: float) -> list:
        self._ensure_directory()
        self._current = None
        self.prune(_reserve=self._segment_bytes)
        path = self.directory / "reveal-{0:013d}-{1}.jsonl".format(int(now * 1000), os.getpid())
        size = path.stat().st_size if path.exists() else 0
        self._current = [path, now, size]
        return self._current

    def _ensure_directory(self, directory: Optional[pathlib.Path] = None) -> None:
        directory = directory if directory is not None else self.directory
        directory.mkdir(parents=True, exist_ok=True)
        if _POSIX_MODES:
            os.chmod(str(directory), 0o700)

    # ----------------------------------------------------------------- bound

    def _segments(self) -> list:
        """``[(start_seconds, path, size)]``, oldest first."""
        found = []
        try:
            names = os.listdir(str(self.directory))
        except FileNotFoundError:
            return []
        for name in names:
            match = _SEGMENT.match(name)
            if not match:
                continue
            path = self.directory / name
            try:
                size = path.stat().st_size
            except FileNotFoundError:
                continue
            found.append((int(match.group(1)) / 1000.0, int(match.group(2)), path, size))
        found.sort()
        return [(start, path, size) for start, _pid, path, size in found]

    def prune(self, *, _reserve: int = 0) -> None:
        """Delete expired segments, then the oldest while the total would exceed the bound,
        then the keys no remaining segment can need."""
        with self._lock:
            now = self._clock()
            keep = []
            for start, path, size in self._segments():
                if start + self._slice + self.retention_seconds <= now:
                    self._remove(path)
                else:
                    keep.append((path, size))
            total = sum(size for _path, size in keep) + _reserve
            while keep and total > self.max_bytes:
                path, size = keep.pop(0)
                self._remove(path)
                total -= size
            self._prune_keys(now)

    def _remove(self, path: pathlib.Path) -> None:
        try:
            os.unlink(str(path))
        except FileNotFoundError:
            pass
        if self._current is not None and self._current[0] == path:
            self._current = None

    def disk_bytes(self) -> int:
        return sum(size for _start, _path, size in self._segments())

    # ------------------------------------------------------------------ read

    def entries(self, *, since: Optional[float] = None) -> Iterator[dict]:
        """Every entry still inside the retention window, segment by segment, oldest first.

        THE read path: every line goes through ``_unseal``. A line that will not decode (a
        torn last line after a crash) is skipped and counted in ``unreadable``. ``since``
        narrows the window further (seconds since the epoch). Reading is an explicit act:
        nothing in the logging chain ever reads the buffer.
        """
        floor = self._clock() - self.retention_seconds
        if since is not None:
            floor = max(floor, since)
        self.unreadable = 0
        for _start, path, _size in self._segments():
            try:
                data = path.read_bytes()
            except FileNotFoundError:
                continue
            for raw in data.split(b"\n"):
                if not raw:
                    continue
                try:
                    entry = json.loads(self._unseal(raw).decode("utf-8"))
                except Exception:
                    self.unreadable += 1
                    continue
                stamp = entry.get("t") if isinstance(entry, dict) else None
                if isinstance(stamp, (int, float)) and stamp >= floor:
                    yield entry

    # ------------------------------------------------------------- self-test

    def self_test(self) -> None:
        """EXERCISE the buffer; raise ``RevealBufferUnavailable`` naming every problem.

        Writable (a probe goes out through ``_seal`` and back through ``_unseal`` in a
        payload-free file), ENCRYPTED (the probe's bytes on disk are not its plaintext, and
        the round trip uses a key read back from the key directory), owner-only (both
        directories and every segment, where the platform has POSIX modes; on Windows, both
        directories inside the user's own profile, checked before anything is written) and
        bounded (after pruning, the segments fit ``max_bytes``).
        """
        problems = []
        if not _POSIX_MODES:
            problems = _outside_user_profile((self.directory, self.key_directory))
            if problems:
                raise RevealBufferUnavailable(
                    "the reveal buffer is enabled but cannot work: " + "; ".join(problems),
                    problems=tuple(problems))
        try:
            self._ensure_directory()
            self._ensure_directory(self.key_directory)
        except Exception as exc:
            problems.append("{0} or {1} cannot be created ({2}: {3})".format(
                self.directory, self.key_directory, type(exc).__name__, exc))
        else:
            if _POSIX_MODES:
                for directory in (self.directory, self.key_directory):
                    mode = stat.S_IMODE(os.stat(str(directory)).st_mode)
                    if mode & 0o077:
                        problems.append("{0} is open to other accounts (mode {1:o}; must be "
                                        "700)".format(directory, mode))
            probe = self.directory / ".reveal-self-test-{0}".format(os.getpid())
            payload = b'{"t": 0, "field": "self-test", "text": ""}'
            try:
                sealed = self._seal(payload)
                if payload in sealed or b"\n" in sealed:
                    problems.append("{0}: the probe was not encrypted into one line".format(
                        self.directory))
                fd = os.open(str(probe), os.O_WRONLY | os.O_CREAT | os.O_TRUNC
                             | getattr(os, "O_BINARY", 0), 0o600)
                try:
                    os.write(fd, sealed + b"\n")
                finally:
                    os.close(fd)
                with self._lock:
                    opening, self._opening = self._opening, {}     # keys as read from disk
                    try:
                        back = self._unseal(probe.read_bytes().rstrip(b"\n"))
                    finally:
                        self._opening = opening
                if back != payload:
                    problems.append("{0}: a probe read back differently from what was "
                                    "written".format(self.directory))
                if _POSIX_MODES and stat.S_IMODE(os.stat(str(probe)).st_mode) & 0o077:
                    problems.append("{0}: new files are open to other accounts".format(self.directory))
            except Exception as exc:
                problems.append("{0} cannot be written ({1}: {2})".format(
                    self.directory, type(exc).__name__, exc))
            finally:
                try:
                    os.unlink(str(probe))
                except OSError:
                    pass
            try:
                self.prune()
                if _POSIX_MODES:
                    keys = [self.key_directory / name
                            for name in os.listdir(str(self.key_directory)) if _KEY.match(name)]
                    for path in [path for _start, path, _size in self._segments()] + keys:
                        if stat.S_IMODE(os.stat(str(path)).st_mode) & 0o077:
                            problems.append("{0} is open to other accounts".format(path))
                total = self.disk_bytes()
                if total > self.max_bytes:
                    problems.append("{0} holds {1} bytes, over its bound of {2}".format(
                        self.directory, total, self.max_bytes))
            except Exception as exc:
                problems.append("{0} cannot be pruned ({1}: {2})".format(
                    self.directory, type(exc).__name__, exc))
        if problems:
            raise RevealBufferUnavailable(
                "the reveal buffer is enabled but cannot work: " + "; ".join(problems),
                problems=tuple(problems))


def purge_reveal_buffer(directory: Any, key_directory: Any = None) -> None:
    """Delete every segment in ``directory`` and every key in ``key_directory`` (default: the
    ``<name>-keys`` sibling, as ``RevealBuffer``): a retention of zero keeps nothing raw."""
    directory = pathlib.Path(directory)
    if key_directory is None:
        key_directory = directory.with_name(directory.name + "-keys")
    for folder, pattern in ((directory, _SEGMENT), (pathlib.Path(key_directory), _KEY)):
        try:
            names = os.listdir(str(folder))
        except OSError:
            continue
        for name in names:
            if pattern.match(name):
                try:
                    os.unlink(str(folder / name))
                except OSError:
                    pass


def reveal_settings(section: Any) -> tuple[Optional[dict], str]:
    """``(RevealBuffer keyword arguments, "")`` when ``section`` ENABLES the buffer, else
    ``(None, why)``. FAIL SAFE: anything but a well-formed positive retention is off."""
    if section is None:
        return None, "not configured"
    if hasattr(section, "model_dump"):
        section = section.model_dump()
    if not isinstance(section, dict):
        return None, "reveal_buffer is not an object"
    unknown = sorted(str(k) for k in section if k not in _REVEAL_KEYS)
    if unknown:
        return None, "unknown reveal_buffer key(s): " + ", ".join(unknown)
    minutes = section.get("retention_minutes", 0)
    if isinstance(minutes, bool) or not isinstance(minutes, int):
        return None, "retention_minutes is not a whole number"
    if minutes == 0:
        return None, "retention_minutes is 0"
    if not 0 < minutes <= REVEAL_MAX_RETENTION_MINUTES:
        return None, "retention_minutes is outside 1..{0}".format(REVEAL_MAX_RETENTION_MINUTES)
    max_bytes = section.get("max_bytes", REVEAL_DEFAULT_MAX_BYTES)
    if isinstance(max_bytes, bool) or not isinstance(max_bytes, int) \
            or not 0 < max_bytes <= REVEAL_MAX_BYTES:
        return None, "max_bytes is not a whole number in 1..{0}".format(REVEAL_MAX_BYTES)
    return {"retention_seconds": minutes * 60, "max_bytes": max_bytes}, ""


_reveal_buffer: Optional[RevealBuffer] = None
_reveal_resolved = False
_reveal_failure: Optional[BaseException] = None
reveal_buffer_status = "not resolved"


def configure_reveal_buffer(section: Any, directory: Any, *,
                            clock: Callable[[], float] = time.time,
                            key_directory: Any = None) -> Optional[RevealBuffer]:
    """Resolve ``section`` FAIL SAFE and install the result as the process-wide buffer.

    Off unless the section positively enables it; when off, segments and keys an earlier
    enabled run left in ``directory`` and ``key_directory`` are deleted.
    ``reveal_buffer_status`` says which, and why. ENABLED but impossible (the cipher package
    absent): no buffer either -- never a plaintext one -- and ``verify_reveal_buffer``
    refuses startup with the reason.
    """
    global _reveal_buffer, _reveal_resolved, _reveal_failure, reveal_buffer_status
    buffer = None
    _reveal_failure = None
    settings, why = reveal_settings(section)
    if settings is not None:
        try:
            buffer = RevealBuffer(directory, clock=clock, key_directory=key_directory,
                                  **settings)
        except Exception as exc:
            why = "{0}: {1}".format(type(exc).__name__, exc)
            _reveal_failure = exc
    if buffer is None:
        purge_reveal_buffer(directory, key_directory)
    _reveal_buffer, _reveal_resolved = buffer, True
    reveal_buffer_status = "on ({0})".format(directory) if buffer is not None else "off: " + why
    if _redactor is not None:
        _redactor.reveal_buffer = buffer
    return buffer


def get_reveal_buffer() -> Optional[RevealBuffer]:
    """The process-wide buffer from config.json's ``reveal_buffer`` section, or None.

    Resolved once. Configuration that cannot be read -- no settings module, a settings
    module that raises -- is the same as none: no buffer.
    """
    global _reveal_resolved, reveal_buffer_status
    if not _reveal_resolved:
        package = (__package__ or "").rpartition(".")[0]
        try:
            paths = importlib.import_module(".infrastructure.paths", package)
            directory = pathlib.Path(paths.get_logs_dir()) / REVEAL_DIRNAME
            key_directory = pathlib.Path(paths.get_data_dir()) / REVEAL_KEY_DIRNAME
        except Exception as exc:
            _reveal_resolved = True
            reveal_buffer_status = "off: no logs or data directory ({0})".format(
                type(exc).__name__)
            return None
        try:
            settings = importlib.import_module(".config.settings", package).get_settings()
            section = getattr(settings, "reveal_buffer", None)
        except Exception:
            section = None
        configure_reveal_buffer(section, directory, key_directory=key_directory)
    return _reveal_buffer


def verify_reveal_buffer(buffer: Optional[RevealBuffer] = None) -> None:
    """EXERCISE the enabled buffer at startup (the readiness gate's log-sinks check).

    Nothing to verify when it is off. Raises ``RevealBufferUnavailable`` when it is enabled
    but could not be built (the cipher package absent) or fails its self-test, which
    round-trips a probe through the real cipher.
    """
    if buffer is None:
        buffer = get_reveal_buffer()
        if buffer is None and _reveal_failure is not None:
            failure = _reveal_failure
            if isinstance(failure, RevealBufferUnavailable):
                raise RevealBufferUnavailable(str(failure), problems=failure.problems)
            problem = "{0}: {1}".format(type(failure).__name__, failure)
            raise RevealBufferUnavailable(
                "the reveal buffer is enabled but could not be built: " + problem,
                problems=(problem,))
    if buffer is not None:
        buffer.self_test()


# ---------------------------------------------------------------------------
# Export and re-scan: the sanctioned readers of the reveal buffer (ruled 2026-09-22)
# ---------------------------------------------------------------------------
#
# Export is the AGENT-SAFE read path: every retained entry comes out redacted by the CURRENT
# rules unless the caller passes ``reveal=True`` -- an explicit positive action, never a
# default, the same fail-safe rule the buffer itself follows. Re-scan runs the current rules
# over the retained raw text and reports what they catch that the redaction recorded at write
# time did not: a secret an older rule set missed reached the durable log in the clear, and
# this is how it is found inside the retention window. Findings carry the rule, the field and
# the length -- never the value, nor its edges.
#
# Both read ONLY through ``RevealBuffer.entries`` (so through ``_unseal``) and redact through
# ``_redact_text``, which keeps no raw copy: reading the buffer never writes into it.

def _scan_entry(redactor: LogRedactor, entry: dict) -> Optional[tuple[str, list[dict]]]:
    """``(redacted_text, current_metadata)`` for an entry holding text, else None."""
    text = entry.get("text")
    if not isinstance(text, str):
        return None
    key = entry.get("key")
    return redactor._redact_text(
        text, str(entry.get("field", "message")), key=key if isinstance(key, str) else "")


def export_reveal_buffer(buffer: RevealBuffer, redactor: LogRedactor, *, reveal: bool = False,
                         since: Optional[float] = None) -> Iterator[dict]:
    """Every retained entry, REDACTED by ``redactor``'s current rules unless ``reveal``.

    Redacted (the default): ``text`` is replaced as a sink would write it today, ``key`` is
    scanned apart, and ``redactions`` is the CURRENT metadata -- the stored metadata is not
    echoed, since it may carry a value's first and last characters. Any other stored field
    is left out. ``reveal=True`` yields each entry exactly as stored, raw values included.
    An oversize marker carries no text and comes out as it is in either mode.
    """
    for entry in buffer.entries(since=since):
        if reveal:
            yield dict(entry)
            continue
        out = {name: entry[name] for name in ("t", "field", "dropped", "bytes") if name in entry}
        key = entry.get("key")
        if isinstance(key, str) and key:
            out["key"] = redactor._redact_text(key, str(entry.get("field", "")) + "<key>")[0]
        scanned = _scan_entry(redactor, entry)
        if scanned is not None:
            out["text"], out["redactions"] = scanned
        yield out


def _signature(item: Any) -> tuple:
    return (str(item.get("rule")), str(item.get("field")), item.get("length"))


def rescan_reveal_buffer(buffer: RevealBuffer, redactor: LogRedactor, *,
                         since: Optional[float] = None) -> dict:
    """Re-scan the retained raw text with ``redactor``'s current rules.

    Compares, per entry, the redactions the current rules make against the ``redactions``
    recorded when the entry was written, as ``(rule, field, length)``. Returns::

        {"scanned": N, "dropped": N, "unreadable": N,
         "newly_caught": [{"t", "field", "rule", "length"}, ...],
         "no_longer_caught": [{"t", "field", "rule", "length"}, ...]}

    ``newly_caught`` is what the durable log holds unredacted; ``no_longer_caught`` is a
    rule that stopped matching what it once did. ``dropped`` counts oversize markers (no
    text to scan) and ``unreadable`` lines that would not decode.
    """
    report: dict = {"scanned": 0, "dropped": 0, "unreadable": 0,
                    "newly_caught": [], "no_longer_caught": []}
    for entry in buffer.entries(since=since):
        scanned = _scan_entry(redactor, entry)
        if scanned is None:
            report["dropped"] += 1
            continue
        report["scanned"] += 1
        stored = entry.get("redactions")
        remaining: dict = {}
        for item in stored if isinstance(stored, list) else []:
            if isinstance(item, dict):
                sig = _signature(item)
                remaining[sig] = remaining.get(sig, 0) + 1
        for item in scanned[1]:
            sig = _signature(item)
            if remaining.get(sig, 0) > 0:
                remaining[sig] -= 1
            else:
                report["newly_caught"].append(
                    {"t": entry.get("t"), "field": sig[1], "rule": sig[0], "length": sig[2]})
        for sig, count in remaining.items():
            report["no_longer_caught"].extend(
                {"t": entry.get("t"), "field": sig[1], "rule": sig[0], "length": sig[2]}
                for _ in range(count))
    report["unreadable"] = buffer.unreadable
    return report
