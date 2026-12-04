#!/bin/sh


cd "$(dirname "$0")" || exit 1

EXAMPLES_DIR="tests/examples"
PYTHON_SCRIPT="src/config_language.py"


if [ ! -d "$EXAMPLES_DIR" ]; then
    echo "Error: Directory '$EXAMPLES_DIR' not found."
    exit 1
    fi

    if [ ! -f "$PYTHON_SCRIPT" ]; then
        echo "Error: Python script not found at '$PYTHON_SCRIPT'. Check your src path."
        exit 1
        fi

        echo "Starting tests..."
        echo "========================================"

        for file in "$EXAMPLES_DIR"/*; do
            if [ -f "$file" ]; then
                echo "Testing: $file"

                python "$PYTHON_SCRIPT" < "$file"

                if [ $? -eq 0 ]; then
                    echo "SUCCESS: $file"
                    else
                        echo "FAILED: $file"
                        fi

                        echo "----------------------------------------"
                        fi
                        done

                        echo "All tests completed."
