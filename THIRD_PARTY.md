# Third-party components and rights

This is a source distribution. The [existing rights statement](LICENSE) grants no new project license. Package licenses cover their respective components. Retain copyright notices, permission notices and attribution when distributing covered materials.

## Frontend

- [Package manifest](frontend/package.json) and [integrity lock](frontend/package-lock.json) identify the client and toolchain. [Third-party notices](THIRD_PARTY_NOTICES.txt) collect the installed license texts for client runtime and peer entries. Preserve these with any native browser bundle.
- The UI uses [Lucide](https://lucide.dev/license). The package includes ISC terms and separate MIT terms for icons derived from Feather. Keep both.
- Inter and JetBrains Mono are supplied through Fontsource under the [SIL Open Font License 1.1](https://openfontlicense.org/open-font-license-official-text/). Keep the [Inter](frontend/public/licenses/Inter.txt) and [JetBrains Mono](frontend/public/licenses/JetBrains-Mono.txt) copyright statements and licenses with redistributed font files. Respect any reserved font names if modifying fonts.
- The [replay builder](frontend/scripts/portfolio.mjs) emits a dedicated notices file alongside the two local font assets. The browser code in that distribution has a narrower dependency set than the operational console.
- Development tools include components under MPL-2.0 and caniuse-lite under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Dependency trees and browser compatibility datasets are not vendored.

## API, experiments and models

The [Python locks](backend/requirements) distinguish native serving, development, training and container packages. FastAPI, SQLAlchemy and Alembic are MIT-licensed. [Scikit-learn](https://github.com/scikit-learn/scikit-learn/blob/main/COPYING) uses BSD-3-Clause. Check bundled numerical libraries separately before redistributing wheels. The PostgreSQL container uses [Psycopg](https://github.com/psycopg/psycopg/blob/master/LICENSE.txt) with LGPL terms. Review the binary package, linked libraries, corresponding source and relinking obligations before shipping a container. [PGlite](https://github.com/electric-sql/pglite) is a separately installed optional schema test dependency.

The three [serving releases](deploy/serving) contain numeric models and metadata trained on seeded project simulator workloads. The repository includes the [training code](backend/training), evaluation ledgers and synthetic replay projection. It excludes model runtimes, external model weights, customer datasets, raw databases and third-party design references.

[Ollama](https://github.com/ollama/ollama/blob/main/LICENSE) and [Qwen2.5 1.5B](https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct) are optional, separately obtained components. The evaluated [quantized variant](https://ollama.com/library/qwen2.5:1.5b) reported Apache-2.0 model terms. Verify the exact artifact and its license before independent use. This statement does not extend to other model sizes or variants.

The screenshots show the simulator application and its recorded replay. The charts derive from synthetic evaluations. Product and service names identify integrations and imply no endorsement.
