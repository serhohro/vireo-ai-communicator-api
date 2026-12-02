@echo off
:: Run the Vireo Python test suite (same as CI).
::   scripts\test.bat            full suite
::   scripts\test.bat -k crypto  extra pytest arguments are passed through
:: Opt-in suites: VIREO_INTEGRATION=1, VIREO_INTEROP=1, VIREO_LLM_TESTS=1
cd /d "%~dp0\.."

python -c "import pytest" 2>nul || pip install -r requirements.txt

echo == full suite
python -m pytest -q %*
if errorlevel 1 exit /b 1

echo == wire/crypto tests with asserts stripped (python -O)
python -O -m pytest -q tests/unit tests/conformance tests/interop
if errorlevel 1 exit /b 1

echo == module import check
python scripts\import_check.py
