# RingAvity desktop Harness

The desktop app combines a local SQLite project library with the same research canvas as the online workbench. Set a model URL and model name in **Models**. Open a project and use **+** to read a document. Click an attachment to review its contents before sharing an excerpt with your model.

## Run the client

Use Node 24, Python 3.11 or newer, and the Electron version in package.json. The renderer in ../harness/dist is shared across platforms. Rebuild it with pnpm install --frozen-lockfile and pnpm build in ../harness after running python scripts/bundle_tools.py at the repository root.

From this directory:

```sh
tar -xzf office-runtime.tar.gz
npm install
npm start
```

The office-runtime archive contains pinned JavaScript modules and their license notices for offline builds. To regenerate it, install the exact packages listed in officeRuntime and run node stage-office.cjs with the directory of installed modules.

## Release builds

The CI matrix assembles Electron from its checksummed upstream distribution for Windows x64, macOS arm64 and Linux x64. Each build opens a temporary profile and checks that the renderer, research canvas and document worker run. Release archives contain the desktop client and its dependencies. Public records come from RingAvity; connection credentials are managed on the local device.
