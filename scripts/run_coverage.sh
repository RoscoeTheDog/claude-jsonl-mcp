#!/usr/bin/env bash
# [TEMPLATE:FILE id=01KR6N6EEGTXH4AGZ8RDVKQ4Q1]
#
# Run full test coverage report with HTML output
#
# Usage:
#   ./scripts/run_coverage.sh          # Full coverage report
#   ./scripts/run_coverage.sh --unit   # Unit tests only
#   ./scripts/run_coverage.sh --help   # Show help

set -e

# Color output
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
RED='\033[0;31m'
NC='\033[0m' # No Color

# Default values
TEST_PATH="tests/"
COVERAGE_THRESHOLD=80

# Parse arguments
while [[ $# -gt 0 ]]; do
    case $1 in
        --unit)
            TEST_PATH="tests/unit"
            shift
            ;;
        --integration)
            TEST_PATH="tests/integration"
            shift
            ;;
        --security)
            TEST_PATH="tests/security"
            shift
            ;;
        --help)
            echo "Usage: $0 [OPTIONS]"
            echo ""
            echo "Options:"
            echo "  --unit          Run unit tests only"
            echo "  --integration   Run integration tests only"
            echo "  --security      Run security tests only"
            echo "  --help          Show this help message"
            exit 0
            ;;
        *)
            echo -e "${RED}Unknown option: $1${NC}"
            exit 1
            ;;
    esac
done

echo -e "${GREEN}Running tests with coverage...${NC}"
echo "Test path: $TEST_PATH"
echo "Coverage threshold: ${COVERAGE_THRESHOLD}%"
echo ""

# Run pytest with coverage
pytest "$TEST_PATH" \
    --cov=claude_jsonl_mcp \
    --cov-report=term-missing \
    --cov-report=html \
    --cov-fail-under="$COVERAGE_THRESHOLD" \
    -v

# Check exit code
EXIT_CODE=$?

if [ $EXIT_CODE -eq 0 ]; then
    echo ""
    echo -e "${GREEN}[OK] All tests passed and coverage threshold met!${NC}"
    echo -e "${GREEN}HTML coverage report generated: htmlcov/index.html${NC}"
else
    echo ""
    echo -e "${RED}[FAIL] Tests failed or coverage below ${COVERAGE_THRESHOLD}%${NC}"
    echo -e "${YELLOW}Check HTML report for details: htmlcov/index.html${NC}"
fi

exit $EXIT_CODE
