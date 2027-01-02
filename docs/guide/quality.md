# How your project is tested

Nobody has to say which language a project uses. DTE reads its manifests and files, and takes the real test command of each part. **Looking runs nothing of the project**:
its code runs only after you trust the folder, and then only inside the sandbox.

| Found | Tests | Tried with the real tool, in the sandbox, without network |
|---|---|---|
| `pyproject.toml`, `setup.py` or any `.py` | `pytest`, of the project's `.venv` when it has one | yes |
| `package.json` | Vitest, Jest, Mocha or `node --test`, whichever `npm test` names or the project depends on | yes, all four |
| `go.mod` | `go test ./...` | yes |
| `Cargo.toml` | `cargo test --offline` | yes |
| `pom.xml` | Maven, `mvnw` when there is one | yes |
| `build.gradle`, `settings.gradle` (also `.kts`) | Gradle, `gradlew` when there is one | yes |
| `composer.json`, `phpunit.xml` | PHPUnit, or Pest when it is in `vendor` | PHPUnit yes; Pest no |
| `pubspec.yaml` | `flutter test` or `dart test` | yes |

**Several languages.** Up to eight parts, down to four folders deep, are each tested in their own folder, and one failure anywhere refuses the change. A part without tests is named, not hidden.

**An empty folder.** You describe the mission first. The CTO chooses the language from it, among those this computer can test, and says why; the matching commands are set before any code is written,
and the first task has to bring real tests. If what the mission needs is not installed, it stops and says what to install.

**When you are asked.** Only when the files do not answer: a test script DTE cannot read the results of, or a language without a known runner (Ruby, C#, C and others).

## Packages
Agents and checks have no network. Install the packages once, as you always do (`npm install`, `composer install`, `dart pub get`, a first build with Maven or Gradle).
What is installed in the project (`node_modules`, `vendor`, `.venv`, `.dart_tool`) and the download cache of the tools the project uses are shown to agents and checks; what they write there is thrown away.

## Your own command
It has to write a JUnit XML report to `$DTE_REPORT`: exit 0 alone is not accepted. Write a small file outside the repository:
```json
{"name": "make", "test": "make test-junit", "tests": ["tests/*"], "checks": [{"id": "build", "run": "make"}]}
```
Here `make test-junit` stands for whatever runs your tests and writes that report. Then, inside the repository:
```sh
dte profile set ~/make.json
dte release check QA "make test"              # the final gates need commands of their own
dte release check DEVOPS "make"               # needed when there is a Makefile, package.json, Dockerfile, go.mod...
```
`test` runs on every commit, `tests` says which files are tests, and each of the `checks` has to exit with 0. A command you set is never replaced by what DTE finds.

`pytest` has to be in the project's `.venv` or in the system's Python: agents and checks do not see a Python of pyenv or conda.
