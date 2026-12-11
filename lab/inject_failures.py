import os
import subprocess

CASES = [
    ("fail_01", ["--source", "lab/fixtures/fail_01_schema.csv"], {}),
    ("fail_02", ["--source", "lab/fixtures/fail_02_nulls.csv"], {}),
    ("fail_03", [], {"LOAD_PASSWORD": "wrong_password"}),
    ("fail_04", [], {"SLOW_TRANSFORM": "1"}),
]

def main():
    subprocess.run(["python", "-m", "pipeline.run", "--run-id", "good"], check=True)
    for run_id, args, extra_env in CASES:
        env = {**os.environ, **extra_env}
        subprocess.run(["python", "-m", "pipeline.run", "--run-id", run_id, *args], env=env)

if __name__ == "__main__":
    main()
