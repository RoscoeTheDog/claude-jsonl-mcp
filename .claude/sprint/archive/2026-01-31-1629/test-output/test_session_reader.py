#!/usr/bin/env python3
"""Manual test script for session_reader.py implementation."""

import sys
from pathlib import Path

# Add src to path
sys.path.insert(0, str(Path(__file__).parent.parent.parent.parent / 'src'))

from claude_jsonl_mcp.session_reader import (
    encode_project_path,
    parse_jsonl_file,
    MessageType,
)


def test_encode_project_path():
    """Test path encoding function."""
    print("[START] Testing encode_project_path...")

    test_cases = [
        ('C:\\Users\\Admin\\project', 'C--Users-Admin-project'),
        ('/home/user/project', '-home-user-project'),
        ('C:/Users/Admin/Desktop/myproject', 'C--Users-Admin-Desktop-myproject'),
    ]

    for input_path, expected in test_cases:
        result = encode_project_path(input_path)
        status = "[OK]" if result == expected else "[FAIL]"
        print(f"  {status} {input_path} -> {result} (expected: {expected})")

    print()


def test_parse_jsonl():
    """Test JSONL parsing function."""
    print("[START] Testing parse_jsonl_file...")

    test_file = Path(__file__).parent / 'sample.jsonl'

    if not test_file.exists():
        print(f"  [FAIL] Test file not found: {test_file}")
        return

    messages = parse_jsonl_file(test_file)

    print(f"  [OK] Parsed {len(messages)} messages")

    # Expected message types in order
    expected_types = [
        MessageType.USER,
        MessageType.ASSISTANT,
        MessageType.TOOL_USE,
        MessageType.TOOL_RESULT,
        MessageType.QUEUE_OPERATION,
        MessageType.SYSTEM,
        MessageType.FILE_HISTORY,
    ]

    if len(messages) != len(expected_types):
        print(f"  [FAIL] Expected {len(expected_types)} messages, got {len(messages)}")
        return

    print("\n  Message breakdown:")
    for i, (msg, expected_type) in enumerate(zip(messages, expected_types), start=1):
        status = "[OK]" if msg.type == expected_type else "[FAIL]"
        print(f"    {status} Message {i}: {msg.type.value} (expected: {expected_type.value})")

        # Additional checks for tool messages
        if msg.type == MessageType.TOOL_USE:
            tool_status = "[OK]" if msg.tool_name == "Read" else "[FAIL]"
            print(f"      {tool_status} Tool name: {msg.tool_name}")
            id_status = "[OK]" if msg.tool_id == "toolu_01ABC123" else "[FAIL]"
            print(f"      {id_status} Tool ID: {msg.tool_id}")

        if msg.type == MessageType.TOOL_RESULT:
            id_status = "[OK]" if msg.tool_id == "toolu_01ABC123" else "[FAIL]"
            print(f"      {id_status} Tool use ID: {msg.tool_id}")

    print()


if __name__ == '__main__':
    print("=" * 60)
    print("Session Reader Manual Test")
    print("=" * 60)
    print()

    test_encode_project_path()
    test_parse_jsonl()

    print("=" * 60)
    print("Test complete!")
    print("=" * 60)
