# Framework Detection and Upgrade Path Analysis

Before generating reports in Stage 5, analyze each repo's build files to detect framework versions and produce a `dependency-analysis.json` file. This enables versioned "Technology Distribution", "Recommended Upgrade Path", and per-app Framework/Upgrade columns in the Application Assessment Matrix.

## Output Format

Write the results to `dependency-analysis.json`:

```json
{
  "upgradePaths": [
    {
      "framework": "Java 17",
      "detectedIn": ["repo-name-1", "repo-name-2"],
      "apps": 2,
      "recommendation": "Upgrade to Java 25",
      "rationale": "Java 25 is the latest LTS version supported by GitHub Copilot Modernization, enabling automated upgrades with minimal manual effort."
    },
    {
      "framework": "Spring Boot 3.2.x",
      "detectedIn": ["repo-name-1"],
      "apps": 1,
      "recommendation": "Upgrade to Spring Boot 4.0",
      "rationale": "Spring Boot 4.0 is the latest LTS version supported by GitHub Copilot Modernization, enabling automated upgrades with minimal manual effort."
    }
  ]
}
```

Each entry represents a unique framework+version detected across repos. The `detectedIn` array uses the same repo names as the `--repo-names` argument to `generate_reports.py`.

## Detection Rules by Framework

### Java Version

**Files to check** (in priority order):
1. `pom.xml` (priority 0 — most authoritative)
2. `build.gradle` / `build.gradle.kts` (priority 0)
3. `gradle.properties` (priority 1)
4. `Dockerfile` (priority 2 — least authoritative)

**pom.xml** — check `<properties>` for (first match wins):
- `<java.version>17</java.version>`
- `<maven.compiler.source>17</maven.compiler.source>`
- `<maven.compiler.target>17</maven.compiler.target>`
- `<maven.compiler.release>17</maven.compiler.release>`

**build.gradle** — look for:
- `sourceCompatibility = JavaVersion.VERSION_17` or `sourceCompatibility = '17'` or `sourceCompatibility = 17`
- `JavaLanguageVersion.of(17)`
- `targetCompatibility = '17'`

**gradle.properties** — look for:
- `javaVersion=17` or `sourceCompatibility=17`

**Dockerfile** — look for `FROM` lines:
- Direct: `FROM openjdk:17`, `FROM eclipse-temurin:21`, `FROM amazoncorretto:17`
- Composite: `FROM maven:3.8-eclipse-temurin-8`, `FROM gradle:8.5-jdk17`

**Version normalization:**
- `1.8` → `8` (for versions 1.5–1.8)
- `JavaVersion.VERSION_17` → `17`
- `17.0.2` → `17` (strip minor/patch)

**Display name:** `Java {version}` (e.g., "Java 17", "Java 21")

### Spring Boot Version

**Files to check:**
1. `pom.xml`
2. `build.gradle` / `build.gradle.kts`

**pom.xml** — check in order:
1. `<parent>` with `<artifactId>spring-boot-starter-parent</artifactId>` → use `<version>`
2. `<properties><spring-boot.version>` value
3. Dependencies with `groupId=org.springframework.boot` and `artifactId` starting with `spring-boot-starter` → use explicit `<version>`

**build.gradle** — look for:
- Plugin: `id 'org.springframework.boot' version '3.2.5'` or `id("org.springframework.boot") version "3.2.5"`
- Dependency: `org.springframework.boot:spring-boot-starter-web:3.2.5`

**Display name:** `Spring Boot {major}.{minor}.x` (e.g., "Spring Boot 3.2.x")
- Version `3.2.5` → display as `3.2.x`

### Spring Framework Version

**Files to check:** `pom.xml`, `build.gradle`

Look for `spring-framework-bom` or `spring-core` dependency versions.

**Display name:** `Spring Framework {major}.{minor}.x` (e.g., "Spring Framework 6.1.x")

### .NET Version

**Files to check:** `*.csproj`, `*.fsproj`, `*.vbproj`

Look for `<TargetFramework>` or `<TargetFrameworks>` in `<PropertyGroup>`:
- `net8.0` → ".NET 8.0"
- `net48` → ".NET Framework 4.8"
- `netstandard2.0` → ".NET Standard 2.0"

### Java EE / Jakarta EE

**Files to check:** `pom.xml`

Look for dependencies with `groupId=javax` (Java EE) or `groupId=jakarta` (Jakarta EE) and version info.

**Display name:** `Java EE {version}` or `Jakarta EE {version}`

## Upgrade Recommendations

Once a framework is detected, apply these upgrade rules:

| Framework | Condition | Recommendation | Rationale |
|-----------|-----------|----------------|-----------|
| Java | version < 25 | Upgrade to Java 25 | Java 25 is the latest LTS version supported by GitHub Copilot Modernization. |
| Java | version >= 25 | *(skip — already latest)* | |
| Spring Boot | major < 4 | Upgrade to Spring Boot 4.0 | Spring Boot 4.0 is the latest LTS version supported by GitHub Copilot Modernization. |
| Spring Boot | major >= 4 | *(skip — already latest)* | |
| Spring Framework | major < 7 | Upgrade to Spring Framework 7.0 | Spring Framework 7.0 is the latest LTS version supported by GitHub Copilot Modernization. |
| .NET Framework | any | Migrate to .NET 10 | .NET 10 is the latest LTS version supported by GitHub Copilot Modernization. |
| .NET (modern) | major < 10 | Upgrade to .NET 10 | .NET 10 is the latest LTS version supported by GitHub Copilot Modernization. |
| .NET (modern) | major >= 10 | *(skip — already latest)* | |
| Java EE | any | Migrate to Jakarta EE 11 | Jakarta EE 11 is the latest LTS version supported by GitHub Copilot Modernization. |
| Jakarta EE | major < 11 | Upgrade to Jakarta EE 11 | Jakarta EE 11 is the latest LTS version supported by GitHub Copilot Modernization. |
| Jakarta EE | major >= 11 | *(skip — already latest)* | |

Only include frameworks that need an upgrade in the `upgradePaths` output. Skip frameworks already at the latest version.

## Deduplication

When the same framework+version is detected from multiple files in the same repo (e.g., Java 17 from both `pom.xml` and `Dockerfile`), keep only the most authoritative source (lowest priority number). Different versions within the same repo are kept as separate entries.

## Workflow

1. For each assessed repo, read its build files (`pom.xml`, `build.gradle`, `*.csproj`, etc.)
2. Apply the detection rules above to identify framework versions
3. Group detections by display name across all repos
4. Apply upgrade recommendations
5. Write results to `dependency-analysis.json`
6. Pass to `generate_reports.py` via `--dependency-analysis dependency-analysis.json`
