"""Content scanner: detect sensitive data (credentials, keys, mnemonics) in text.

Canonical home for cross-cutting content-scanning utility. Originally lifted
from components/templates/daemon-service/resources/snippets/python/server/security/
common/content_scanner.py (per Q4 design lock; see components/urds/.claude-tooling/
research/backport-and-cross-cutting-design-v1.0.md).

Used by:
- Component backport flows (/upstream:PUSH_URDS, PUSH_DAEMON) -- privacy gate before composing diffs (PUSH_<handle>_PROTOCOL STEP 2.5)
- components/templates/daemon-service template adopters (via Style G REDIRECT shim)
- Any future cross-cutting flow that needs content scanning

This is a stdlib-only refactor of the daemon-service original (which used
pydantic + loguru). Behavior is preserved: 11 default deny rules + BIP-39
mnemonic detection, allow/deny priority, full-scan mode, redaction.

The BIP-39 wordlist is BUNDLED in this module (see ``_BIP39_ENGLISH_WORDS``). It
used to be imported from ``python-mnemonic``, which made the seed-phrase rule the
one rule that silently disabled itself wherever that package was absent -- the very
failure the paragraph below describes, inside the file that describes it.

STDLIB-ONLY IS A REQUIREMENT, NOT A STYLE CHOICE. Do not add a dependency here,
however convenient. The backport privacy gate invokes this file as
``Bash("python {ADOPTER_ROOT}/scripts/content_scanner.py --paths ... --json")``
(PUSH_DAEMON_PROTOCOL STEP 2.5): the SYSTEM interpreter, from an arbitrary
adopter root, with no venv activated and before any install step has run. An
import that environment cannot satisfy does not surface as a scanner error --
the protocol catches the non-zero exit as ``SCANNER_NOT_DEPLOYED`` and
downgrades to "manual review required". The gate that exists to keep
credentials out of a public upstream is then silently replaced by a human
promise. The failure mode is a DISABLED GATE rather than a crash, which is
exactly why nobody would notice it.

CLI usage:
    # Scan stdin, emit JSON
    cat file.txt | python content_scanner.py --json

    # Scan a file path
    python content_scanner.py --json --input file.txt

    # Scan with adopter-extended rules
    python content_scanner.py --json --rules-from .template-manifest.json --input file.txt

    # Redact in-place (writes redacted output to --output, dry-run if omitted)
    python content_scanner.py --redact --input file.txt --output /tmp/redacted.txt

Exit codes:
    0  no matches
    1  matches found (security findings)
    2  validation error (bad input, bad rules file)
"""

from __future__ import annotations

import argparse
import json
import logging
import re
import sys
from dataclasses import asdict, dataclass
from functools import lru_cache
from pathlib import Path
from typing import Literal

logger = logging.getLogger(__name__)


# ===========================================================================
# Models
# ===========================================================================


@dataclass
class ContentRule:
    """A single content-scanning rule for detecting sensitive data."""

    name: str
    pattern: str
    action: Literal["deny", "allow"] = "deny"
    priority: int = 0


@dataclass
class ScanMatch:
    """A single sensitive-content match found during scanning."""

    rule_name: str
    line_number: int  # 1-based
    match_span: tuple[int, int]  # (start, end) char offsets within the line


@dataclass
class RedactionEntry:
    """Record of a single redaction operation."""

    id: int
    rule_name: str
    line: int
    col_start: int
    col_end: int
    original_length: int


# ===========================================================================
# BIP-39 helpers (programmatic mnemonic detection)
# ===========================================================================

# Sentinel emitted by ContentScanner.redact() for scrubbed spans:
#   <<REDACTED:rule_name:id>>   metadata exposed
#   <<REDACTED>>                metadata hidden
# Matching both shapes matters for the READ side. A caller that scrubs content on
# the way out must be able to tell already-redacted text from raw text, because
# round-tripping redacted output back to a write path persists the placeholder and
# destroys the real secret behind it -- the value is gone from disk and the
# placeholder is what remains. Write paths therefore reject content containing a
# placeholder unless explicitly overridden.
#
# Backported 2026-09-22 from async-crud-mcp, which had it while the canonical copy
# did not; the template redirect shim names that repo's fixes as targeting this
# file. Stdlib-only, as this module must remain: the backport privacy gate runs it
# with the SYSTEM interpreter from an adopter root, no venv, before any install
# step, and an unsatisfiable import there disables the gate rather than failing it.
_REDACTION_PLACEHOLDER_RE = re.compile(r"<<REDACTED(?::[^>]*)?>>")


def contains_redaction_placeholder(text: str) -> bool:
    """Return True if text already carries a placeholder produced by redact().

    Use this to refuse writing scrubbed output back to a source of truth, and to
    avoid double-redacting text that has already been through the scanner.
    """
    return _REDACTION_PLACEHOLDER_RE.search(text) is not None


_ENGLISH_FUNCTION_WORDS: frozenset[str] = frozenset(
    {
        "a", "an", "the", "and", "or", "but", "nor", "so", "yet",
        "both", "either", "neither", "not", "only", "whether",
        "if", "unless", "until", "while", "although", "because", "since",
        "as", "for", "in", "on", "at", "to", "by", "with", "from",
        "of", "about", "above", "after", "before", "between", "during",
        "into", "through", "under", "over", "around", "without",
        "is", "are", "was", "were", "be", "been", "being",
        "have", "has", "had", "do", "does", "did", "will", "would",
        "shall", "should", "may", "might", "must", "can", "could",
        "it", "its", "this", "that", "these", "those",
        "i", "we", "you", "he", "she", "they", "me", "us", "him", "her",
        "them", "my", "our", "your", "his", "their", "who", "which",
        "what", "when", "where", "why", "how", "all", "any", "each",
        "every", "no", "some", "such", "than", "then", "there",
    }
)


_BIP39_EXPECTED_WORDS = 2048

# The BIP-39 English wordlist: a fixed, public, 2048-word constant of the specification.
# Bundled deliberately -- see _load_bip39_wordset below for why it is not an import.
_BIP39_ENGLISH_WORDS = """\
abandon ability able about above absent absorb abstract absurd abuse access accident
account accuse achieve acid acoustic acquire across act action actor actress actual
adapt add addict address adjust admit adult advance advice aerobic affair afford afraid
again age agent agree ahead aim air airport aisle alarm album alcohol alert alien all
alley allow almost alone alpha already also alter always amateur amazing among amount
amused analyst anchor ancient anger angle angry animal ankle announce annual another
answer antenna antique anxiety any apart apology appear apple approve april arch arctic
area arena argue arm armed armor army around arrange arrest arrive arrow art artefact
artist artwork ask aspect assault asset assist assume asthma athlete atom attack attend
attitude attract auction audit august aunt author auto autumn average avocado avoid
awake aware away awesome awful awkward axis baby bachelor bacon badge bag balance
balcony ball bamboo banana banner bar barely bargain barrel base basic basket battle
beach bean beauty because become beef before begin behave behind believe below belt
bench benefit best betray better between beyond bicycle bid bike bind biology bird birth
bitter black blade blame blanket blast bleak bless blind blood blossom blouse blue blur
blush board boat body boil bomb bone bonus book boost border boring borrow boss bottom
bounce box boy bracket brain brand brass brave bread breeze brick bridge brief bright
bring brisk broccoli broken bronze broom brother brown brush bubble buddy budget buffalo
build bulb bulk bullet bundle bunker burden burger burst bus business busy butter buyer
buzz cabbage cabin cable cactus cage cake call calm camera camp can canal cancel candy
cannon canoe canvas canyon capable capital captain car carbon card cargo carpet carry
cart case cash casino castle casual cat catalog catch category cattle caught cause
caution cave ceiling celery cement census century cereal certain chair chalk champion
change chaos chapter charge chase chat cheap check cheese chef cherry chest chicken
chief child chimney choice choose chronic chuckle chunk churn cigar cinnamon circle
citizen city civil claim clap clarify claw clay clean clerk clever click client cliff
climb clinic clip clock clog close cloth cloud clown club clump cluster clutch coach
coast coconut code coffee coil coin collect color column combine come comfort comic
common company concert conduct confirm congress connect consider control convince cook
cool copper copy coral core corn correct cost cotton couch country couple course cousin
cover coyote crack cradle craft cram crane crash crater crawl crazy cream credit creek
crew cricket crime crisp critic crop cross crouch crowd crucial cruel cruise crumble
crunch crush cry crystal cube culture cup cupboard curious current curtain curve cushion
custom cute cycle dad damage damp dance danger daring dash daughter dawn day deal debate
debris decade december decide decline decorate decrease deer defense define defy degree
delay deliver demand demise denial dentist deny depart depend deposit depth deputy
derive describe desert design desk despair destroy detail detect develop device devote
diagram dial diamond diary dice diesel diet differ digital dignity dilemma dinner
dinosaur direct dirt disagree discover disease dish dismiss disorder display distance
divert divide divorce dizzy doctor document dog doll dolphin domain donate donkey donor
door dose double dove draft dragon drama drastic draw dream dress drift drill drink drip
drive drop drum dry duck dumb dune during dust dutch duty dwarf dynamic eager eagle
early earn earth easily east easy echo ecology economy edge edit educate effort egg
eight either elbow elder electric elegant element elephant elevator elite else embark
embody embrace emerge emotion employ empower empty enable enact end endless endorse
enemy energy enforce engage engine enhance enjoy enlist enough enrich enroll ensure
enter entire entry envelope episode equal equip era erase erode erosion error erupt
escape essay essence estate eternal ethics evidence evil evoke evolve exact example
excess exchange excite exclude excuse execute exercise exhaust exhibit exile exist exit
exotic expand expect expire explain expose express extend extra eye eyebrow fabric face
faculty fade faint faith fall false fame family famous fan fancy fantasy farm fashion
fat fatal father fatigue fault favorite feature february federal fee feed feel female
fence festival fetch fever few fiber fiction field figure file film filter final find
fine finger finish fire firm first fiscal fish fit fitness fix flag flame flash flat
flavor flee flight flip float flock floor flower fluid flush fly foam focus fog foil
fold follow food foot force forest forget fork fortune forum forward fossil foster found
fox fragile frame frequent fresh friend fringe frog front frost frown frozen fruit fuel
fun funny furnace fury future gadget gain galaxy gallery game gap garage garbage garden
garlic garment gas gasp gate gather gauge gaze general genius genre gentle genuine
gesture ghost giant gift giggle ginger giraffe girl give glad glance glare glass glide
glimpse globe gloom glory glove glow glue goat goddess gold good goose gorilla gospel
gossip govern gown grab grace grain grant grape grass gravity great green grid grief
grit grocery group grow grunt guard guess guide guilt guitar gun gym habit hair half
hammer hamster hand happy harbor hard harsh harvest hat have hawk hazard head health
heart heavy hedgehog height hello helmet help hen hero hidden high hill hint hip hire
history hobby hockey hold hole holiday hollow home honey hood hope horn horror horse
hospital host hotel hour hover hub huge human humble humor hundred hungry hunt hurdle
hurry hurt husband hybrid ice icon idea identify idle ignore ill illegal illness image
imitate immense immune impact impose improve impulse inch include income increase index
indicate indoor industry infant inflict inform inhale inherit initial inject injury
inmate inner innocent input inquiry insane insect inside inspire install intact interest
into invest invite involve iron island isolate issue item ivory jacket jaguar jar jazz
jealous jeans jelly jewel job join joke journey joy judge juice jump jungle junior junk
just kangaroo keen keep ketchup key kick kid kidney kind kingdom kiss kit kitchen kite
kitten kiwi knee knife knock know lab label labor ladder lady lake lamp language laptop
large later latin laugh laundry lava law lawn lawsuit layer lazy leader leaf learn leave
lecture left leg legal legend leisure lemon lend length lens leopard lesson letter level
liar liberty library license life lift light like limb limit link lion liquid list
little live lizard load loan lobster local lock logic lonely long loop lottery loud
lounge love loyal lucky luggage lumber lunar lunch luxury lyrics machine mad magic
magnet maid mail main major make mammal man manage mandate mango mansion manual maple
marble march margin marine market marriage mask mass master match material math matrix
matter maximum maze meadow mean measure meat mechanic medal media melody melt member
memory mention menu mercy merge merit merry mesh message metal method middle midnight
milk million mimic mind minimum minor minute miracle mirror misery miss mistake mix
mixed mixture mobile model modify mom moment monitor monkey monster month moon moral
more morning mosquito mother motion motor mountain mouse move movie much muffin mule
multiply muscle museum mushroom music must mutual myself mystery myth naive name napkin
narrow nasty nation nature near neck need negative neglect neither nephew nerve nest net
network neutral never news next nice night noble noise nominee noodle normal north nose
notable note nothing notice novel now nuclear number nurse nut oak obey object oblige
obscure observe obtain obvious occur ocean october odor off offer office often oil okay
old olive olympic omit once one onion online only open opera opinion oppose option
orange orbit orchard order ordinary organ orient original orphan ostrich other outdoor
outer output outside oval oven over own owner oxygen oyster ozone pact paddle page pair
palace palm panda panel panic panther paper parade parent park parrot party pass patch
path patient patrol pattern pause pave payment peace peanut pear peasant pelican pen
penalty pencil people pepper perfect permit person pet phone photo phrase physical piano
picnic picture piece pig pigeon pill pilot pink pioneer pipe pistol pitch pizza place
planet plastic plate play please pledge pluck plug plunge poem poet point polar pole
police pond pony pool popular portion position possible post potato pottery poverty
powder power practice praise predict prefer prepare present pretty prevent price pride
primary print priority prison private prize problem process produce profit program
project promote proof property prosper protect proud provide public pudding pull pulp
pulse pumpkin punch pupil puppy purchase purity purpose purse push put puzzle pyramid
quality quantum quarter question quick quit quiz quote rabbit raccoon race rack radar
radio rail rain raise rally ramp ranch random range rapid rare rate rather raven raw
razor ready real reason rebel rebuild recall receive recipe record recycle reduce
reflect reform refuse region regret regular reject relax release relief rely remain
remember remind remove render renew rent reopen repair repeat replace report require
rescue resemble resist resource response result retire retreat return reunion reveal
review reward rhythm rib ribbon rice rich ride ridge rifle right rigid ring riot ripple
risk ritual rival river road roast robot robust rocket romance roof rookie room rose
rotate rough round route royal rubber rude rug rule run runway rural sad saddle sadness
safe sail salad salmon salon salt salute same sample sand satisfy satoshi sauce sausage
save say scale scan scare scatter scene scheme school science scissors scorpion scout
scrap screen script scrub sea search season seat second secret section security seed
seek segment select sell seminar senior sense sentence series service session settle
setup seven shadow shaft shallow share shed shell sheriff shield shift shine ship shiver
shock shoe shoot shop short shoulder shove shrimp shrug shuffle shy sibling sick side
siege sight sign silent silk silly silver similar simple since sing siren sister situate
six size skate sketch ski skill skin skirt skull slab slam sleep slender slice slide
slight slim slogan slot slow slush small smart smile smoke smooth snack snake snap sniff
snow soap soccer social sock soda soft solar soldier solid solution solve someone song
soon sorry sort soul sound soup source south space spare spatial spawn speak special
speed spell spend sphere spice spider spike spin spirit split spoil sponsor spoon sport
spot spray spread spring spy square squeeze squirrel stable stadium staff stage stairs
stamp stand start state stay steak steel stem step stereo stick still sting stock
stomach stone stool story stove strategy street strike strong struggle student stuff
stumble style subject submit subway success such sudden suffer sugar suggest suit summer
sun sunny sunset super supply supreme sure surface surge surprise surround survey
suspect sustain swallow swamp swap swarm swear sweet swift swim swing switch sword
symbol symptom syrup system table tackle tag tail talent talk tank tape target task
taste tattoo taxi teach team tell ten tenant tennis tent term test text thank that theme
then theory there they thing this thought three thrive throw thumb thunder ticket tide
tiger tilt timber time tiny tip tired tissue title toast tobacco today toddler toe
together toilet token tomato tomorrow tone tongue tonight tool tooth top topic topple
torch tornado tortoise toss total tourist toward tower town toy track trade traffic
tragic train transfer trap trash travel tray treat tree trend trial tribe trick trigger
trim trip trophy trouble truck true truly trumpet trust truth try tube tuition tumble
tuna tunnel turkey turn turtle twelve twenty twice twin twist two type typical ugly
umbrella unable unaware uncle uncover under undo unfair unfold unhappy uniform unique
unit universe unknown unlock until unusual unveil update upgrade uphold upon upper upset
urban urge usage use used useful useless usual utility vacant vacuum vague valid valley
valve van vanish vapor various vast vault vehicle velvet vendor venture venue verb
verify version very vessel veteran viable vibrant vicious victory video view village
vintage violin virtual virus visa visit visual vital vivid vocal voice void volcano
volume vote voyage wage wagon wait walk wall walnut want warfare warm warrior wash wasp
waste water wave way wealth weapon wear weasel weather web wedding weekend weird welcome
west wet whale what wheat wheel when where whip whisper wide width wife wild will win
window wine wing wink winner winter wire wisdom wise wish witness wolf woman wonder wood
wool word work world worry worth wrap wreck wrestle wrist write wrong yard year yellow
you young youth zebra zero zone zoo
"""


@lru_cache(maxsize=1)
def _load_bip39_wordset() -> frozenset[str]:
    """Return the bundled BIP-39 English wordlist.

    Bundled rather than imported from ``python-mnemonic`` or read from a sibling data
    file, because both alternatives reintroduce the failure this replaces. The import is
    unsatisfiable under the SYSTEM interpreter the backport privacy gate uses; a sibling
    data file is silently dropped when the daemon-service template copies this module into
    an adopter. In either case ``_load_bip39_wordset`` returned an empty set, every call to
    ``check_mnemonic_sequence`` answered False, and seed phrases were reported CLEAN --
    the highest-stakes rule here, failing open and silently.

    Raises rather than returning empty: reporting content clean without a wordlist is
    exactly the outcome this guard exists to prevent.
    """
    words = frozenset(_BIP39_ENGLISH_WORDS.split())
    if len(words) != _BIP39_EXPECTED_WORDS:
        raise RuntimeError(
            "BIP-39 wordlist is corrupt: expected {0} words, found {1}. Refusing to run "
            "seed-phrase detection, because reporting content clean without it is the "
            "failure this guard exists to prevent.".format(
                _BIP39_EXPECTED_WORDS, len(words)
            )
        )
    return words


def check_mnemonic_sequence(line: str, *, min_consecutive: int = 6) -> bool:
    """Check whether a line contains a BIP-39 mnemonic word sequence."""
    bip39 = _load_bip39_wordset()
    if not bip39:
        return False

    words = re.findall(r"[a-z]+", line.lower())
    if not words:
        return False

    best_run: list[str] = []
    current_run: list[str] = []
    for word in words:
        if word in bip39:
            current_run.append(word)
            if len(current_run) > len(best_run):
                best_run = list(current_run)
        else:
            current_run = []

    if not best_run:
        return False

    has_function_word = bool(_ENGLISH_FUNCTION_WORDS & set(best_run))
    threshold = max(12, min_consecutive) if has_function_word else min_consecutive
    return len(best_run) >= threshold


def find_mnemonic_spans(line: str, *, min_consecutive: int = 6) -> list[tuple[int, int]]:
    """Find character-offset spans of BIP-39 mnemonic word sequences."""
    bip39 = _load_bip39_wordset()
    if not bip39:
        return []

    tokens: list[tuple[str, int, int]] = [
        (m.group().lower(), m.start(), m.end())
        for m in re.finditer(r"[a-zA-Z]+", line)
    ]

    spans: list[tuple[int, int]] = []
    i = 0
    while i < len(tokens):
        word, start, end = tokens[i]
        if word in bip39:
            run_tokens = [(word, start, end)]
            j = i + 1
            while j < len(tokens) and tokens[j][0] in bip39:
                run_tokens.append(tokens[j])
                j += 1
            run_words = [t[0] for t in run_tokens]
            has_function_word = bool(_ENGLISH_FUNCTION_WORDS & set(run_words))
            threshold = max(12, min_consecutive) if has_function_word else min_consecutive
            if len(run_tokens) >= threshold:
                span_start = run_tokens[0][1]
                span_end = run_tokens[-1][2]
                spans.append((span_start, span_end))
            i = j
        else:
            i += 1

    return spans


# ===========================================================================
# ContentScanner
# ===========================================================================


class ContentScanner:
    """Scans text for sensitive data patterns and redacts matches."""

    def __init__(self, rules: list[ContentRule], enabled: bool = True) -> None:
        self._enabled = enabled

        sorted_rules = sorted(rules, key=lambda r: r.priority, reverse=True)

        self._allow_rules: list[tuple[re.Pattern, ContentRule]] = []
        self._deny_rules: list[tuple[re.Pattern, ContentRule]] = []
        for rule in sorted_rules:
            try:
                compiled = re.compile(rule.pattern)
            except re.error as exc:
                logger.warning(
                    "ContentRule %r has invalid pattern %r: %s; rule skipped",
                    rule.name, rule.pattern, exc,
                )
                continue
            if rule.action == "allow":
                self._allow_rules.append((compiled, rule))
            else:
                self._deny_rules.append((compiled, rule))

    def _line_is_allowed(self, line: str) -> bool:
        for pattern, _ in self._allow_rules:
            if pattern.search(line):
                return True
        return False

    def scan_content(self, text: str) -> list[ScanMatch]:
        """Scan text for sensitive content; collect all matches."""
        if not self._enabled:
            return []

        matches: list[ScanMatch] = []
        for lineno, line in enumerate(text.splitlines(), start=1):
            if self._line_is_allowed(line):
                continue

            for pattern, rule in self._deny_rules:
                for m in pattern.finditer(line):
                    matches.append(
                        ScanMatch(
                            rule_name=rule.name,
                            line_number=lineno,
                            match_span=(m.start(), m.end()),
                        )
                    )

            if check_mnemonic_sequence(line):
                spans = find_mnemonic_spans(line)
                span = spans[0] if spans else (0, len(line))
                matches.append(
                    ScanMatch(
                        rule_name="bip39-mnemonic",
                        line_number=lineno,
                        match_span=span,
                    )
                )

        return matches

    def redact(self, text: str) -> tuple[str, list[RedactionEntry]]:
        """Redact sensitive content; replace matches with placeholders."""
        if not self._enabled:
            return text, []

        entries: list[RedactionEntry] = []
        redaction_id = 0
        result_lines: list[str] = []

        for lineno, line in enumerate(text.splitlines(), start=1):
            if self._line_is_allowed(line):
                result_lines.append(line)
                continue

            raw_spans: list[tuple[int, int, str]] = []

            for pattern, rule in self._deny_rules:
                for m in pattern.finditer(line):
                    raw_spans.append((m.start(), m.end(), rule.name))

            for start, end in find_mnemonic_spans(line):
                raw_spans.append((start, end, "bip39-mnemonic"))

            if not raw_spans:
                result_lines.append(line)
                continue

            raw_spans.sort(key=lambda s: (s[0], -(s[1] - s[0])))
            merged: list[tuple[int, int, str]] = []
            for start, end, rule_name in raw_spans:
                if merged and start < merged[-1][1]:
                    prev_start, prev_end, prev_name = merged[-1]
                    if (end - start) > (prev_end - prev_start):
                        merged[-1] = (prev_start, max(prev_end, end), rule_name)
                    else:
                        merged[-1] = (prev_start, max(prev_end, end), prev_name)
                else:
                    merged.append((start, end, rule_name))

            redacted_line = line
            for start, end, rule_name in reversed(merged):
                redaction_id += 1
                original_length = end - start
                placeholder = f"<<REDACTED:{rule_name}:{redaction_id}>>"
                redacted_line = redacted_line[:start] + placeholder + redacted_line[end:]
                entries.append(
                    RedactionEntry(
                        id=redaction_id,
                        rule_name=rule_name,
                        line=lineno,
                        col_start=start,
                        col_end=end,
                        original_length=original_length,
                    )
                )

            result_lines.append(redacted_line)

        redacted_text = "\n".join(result_lines)
        if text.endswith("\n"):
            redacted_text += "\n"

        return redacted_text, entries


# ===========================================================================
# Default rules (11 deny rules covering common credential patterns)
# ===========================================================================


def default_content_scan_rules() -> list[ContentRule]:
    """Return 11 built-in deny rules covering common credential patterns."""
    return [
        ContentRule(
            name="aws-access-key-id",
            pattern=r"AKIA[0-9A-Z]{16}",
        ),
        ContentRule(
            name="aws-secret-key-assignment",
            pattern=r"(?i)aws[_\-\s]?secret[_\-\s]?(?:access[_\-\s]?)?key\s*[:=]\s*['\"]?[A-Za-z0-9+/]{40}['\"]?",
        ),
        ContentRule(
            name="generic-api-key-assignment",
            pattern=r"(?i)(?:api|app)[_\-\s]?(?:key|secret|token)\s*[:=]\s*['\"]?[A-Za-z0-9_\-]{16,}['\"]?",
        ),
        ContentRule(
            name="private-key-header",
            # The algorithm prefix is OPTIONAL: PKCS#8 writes a bare `-----BEGIN PRIVATE
            # KEY-----`, which is the default output of `openssl genpkey` and `ssh-keygen -m
            # PKCS8` and therefore the most common modern shape. Requiring the prefix missed it
            # entirely -- found 2026-09-27 by building a fixture per rule, not by review. `PUBLIC
            # KEY` still cannot match, which the negative control pins.
            pattern=r"-----BEGIN\s+(?:(?:RSA|EC|DSA|OPENSSH|PGP|ENCRYPTED)\s+)?PRIVATE\s+KEY-----",
        ),
        ContentRule(
            name="bearer-auth-token",
            pattern=r"(?i)Authorization\s*:\s*Bearer\s+[A-Za-z0-9\-._~+/]{20,}",
        ),
        ContentRule(
            name="password-assignment",
            pattern=r"(?i)(?:password|passwd|pwd)\s*[:=]\s*['\"]?[^\s'\"]{6,}['\"]?",
        ),
        ContentRule(
            name="connection-string-credentials",
            pattern=r"(?i)(?:mongodb|postgres|postgresql|mysql|redis)(?:\+\w+)?://[^:@\s]+:[^@\s]+@",
        ),
        ContentRule(
            name="jwt-token",
            pattern=r"eyJ[A-Za-z0-9_\-]{10,}\.eyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}",
        ),
        ContentRule(
            name="github-token",
            # Two shapes. `gh[pousr]_` covers the classic PATs, OAuth and refresh tokens; the
            # FINE-GRAINED form is `github_pat_` followed by an underscore-bearing body, which the
            # classic alternative cannot reach -- its third character must be one of `pousr` and
            # `github_pat_` has `i` there, so the two never overlap. Fine-grained tokens have been
            # the default for new PATs since 2022 and were invisible here until 2026-09-27.
            # The `{30,}` floor keeps a bare prose mention of the prefix from matching.
            pattern=r"(?:gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{30,})",
        ),
        ContentRule(
            name="slack-token",
            pattern=r"xox[bpars]-[A-Za-z0-9\-]{10,}",
        ),
        ContentRule(
            name="crypto-hex-private-key",
            pattern=r"(?i)(?:private[_\s]?key|secret|priv)\s*[:=]?\s*['\"]?(?:0x)?[0-9a-fA-F]{64}['\"]?",
        ),
    ]


def load_rules_from_manifest(manifest_path: Path) -> list[ContentRule]:
    """Extract adopter-defined deny patterns from .template-manifest.json.

    Reads `components.<component>.backport.deny_patterns` arrays and adds
    each as a ContentRule with default-priority 10 (higher than built-ins'
    priority 0; adopter rules trump in priority order).
    """
    if not manifest_path.exists():
        return []

    try:
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        logger.warning("manifest %s is invalid JSON: %s; skipping adopter rules", manifest_path, exc)
        return []

    rules: list[ContentRule] = []
    for component_name, component in (data.get("components") or {}).items():
        backport = (component or {}).get("backport") or {}
        for i, pattern in enumerate(backport.get("deny_patterns") or []):
            rules.append(
                ContentRule(
                    name=f"adopter-{component_name}-deny-{i}",
                    pattern=pattern,
                    action="deny",
                    priority=10,
                )
            )

    return rules


# ===========================================================================
# CLI entry point
# ===========================================================================


def _read_input(args: argparse.Namespace) -> str:
    if args.input:
        return Path(args.input).read_text(encoding="utf-8")
    return sys.stdin.read()


def _write_output(text: str, args: argparse.Namespace) -> None:
    if args.output:
        Path(args.output).write_text(text, encoding="utf-8")
    else:
        sys.stdout.write(text)


def _emit_scan_results(matches: list[ScanMatch], args: argparse.Namespace) -> int:
    if args.json:
        payload = {
            "schema_version": "1.0",
            "match_count": len(matches),
            "matches": [asdict(m) for m in matches],
        }
        sys.stdout.write(json.dumps(payload, indent=2) + "\n")
    else:
        for m in matches:
            sys.stdout.write(
                f"line {m.line_number}: {m.rule_name} "
                f"(span {m.match_span[0]}-{m.match_span[1]})\n"
            )
        sys.stdout.write(f"# {len(matches)} match(es) found\n")
    return 1 if matches else 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Scan text for sensitive content (credentials, keys, mnemonics).",
    )
    parser.add_argument(
        "--input", "-i",
        help="Input file path (default: read from stdin)",
    )
    parser.add_argument(
        "--output", "-o",
        help="Output file path for --redact mode (default: stdout)",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emit scan results as JSON",
    )
    parser.add_argument(
        "--redact",
        action="store_true",
        help="Redact mode: emit redacted text instead of scan-result list",
    )
    parser.add_argument(
        "--rules-from",
        type=Path,
        help="Path to .template-manifest.json with adopter deny patterns",
    )
    parser.add_argument(
        "--no-default-rules",
        action="store_true",
        help="Skip built-in 11 default rules (use only --rules-from rules)",
    )
    parser.add_argument(
        "--verbose", "-v",
        action="store_true",
        help="Enable debug logging",
    )

    args = parser.parse_args()

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.WARNING,
        format="%(levelname)s: %(message)s",
    )

    rules: list[ContentRule] = []
    if not args.no_default_rules:
        rules.extend(default_content_scan_rules())
    if args.rules_from:
        rules.extend(load_rules_from_manifest(args.rules_from))

    if not rules:
        logger.error("No rules to scan with (use --rules-from or omit --no-default-rules)")
        return 2

    try:
        text = _read_input(args)
    except OSError as exc:
        logger.error("Cannot read input: %s", exc)
        return 2

    scanner = ContentScanner(rules)

    if args.redact:
        redacted, entries = scanner.redact(text)
        _write_output(redacted, args)
        if args.json:
            sys.stderr.write(
                json.dumps({"redaction_count": len(entries),
                            "entries": [asdict(e) for e in entries]},
                           indent=2) + "\n"
            )
        return 1 if entries else 0
    else:
        matches = scanner.scan_content(text)
        return _emit_scan_results(matches, args)


if __name__ == "__main__":
    sys.exit(main())
