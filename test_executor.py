from pathlib import Path

from execution.executor import DockerExecutor
from validation.static_validator import validate_project


def main() -> None:
    project_dir = Path("generated/current").resolve()

    print("1. Running static validation...", flush=True)
    validation = validate_project(project_dir)

    if validation.issues:
        print("Static validation: PASSED", flush=True)
        for issue in validation.issues:
            print(
                f"- {issue.file}:{issue.line}:{issue.column} "
                f"{issue.message}"
            )
        return

    print("Static validation: PASSED", flush=True)

    print("\n2. Running tests inside Docker...", flush=True)
    executor = DockerExecutor()
    result = executor.execute(project_dir)

    print("\nExecution result:")
    print(f"Exit code: {result.exit_code}")
    print(f"Timed out: {result.timed_out}")

    print("\nSTDOUT:")
    print(result.stdout or "(empty)")

    print("\nSTDERR:")
    print(result.stderr or "(empty)")

    if result.exit_code == 0 and not result.timed_out:
        print("\nDocker execution: PASSED")
    else:
        print("\nDocker execution: FAILED")


if __name__ == "__main__":
    main()