# Simple Management Protocol (SMP) Manager

`smpmgr` is a CLI application for interacting with device firmware over a
**serial (UART or USB)**, **Bluetooth (BLE)**, **UDP**, or **Wirepas** connection.  It can be used as a
reference implementation of the [smp](https://github.com/JPHutchins/smp) and
[smpclient](https://github.com/cthings-co/smpclient) libraries when developing your own SMP
application.

The SMP specification can be found
[here](https://docs.zephyrproject.org/latest/services/device_mgmt/smp_protocol.html).

## Install

You can download a portable executable for Windows, Linux, and macOS from the
[latest releases page](https://github.com/cthings-co/smpmgr/releases/latest).

Install the Python distribution with `pipx install cthingsco-smpmgr`. Run
`smpmgr --help` to see the available commands.

### Wirepas

On Linux with Python 3.11–3.13, use `--wirepas NODE` to connect through the local
Wirepas sink service on the system D-Bus. Supply the node address as an unsigned
32-bit decimal number. The transport uses a fixed 512-byte MTU.

```sh
smpmgr --wirepas 21 os echo 'hello'
smpmgr --wirepas 21 image state-read
smpmgr --wirepas 21 --timeout 15 upgrade zephyr.signed.bin
```

For WMB updates, supply a signed, unpadded MCUboot image. The upload index
(`--slot`, default 0) selects the image. The WMB reports its image states after upload.
When the uploaded hash differs from the active image, `upgrade` requests a test
boot and resets the device. Run `image state-read` after the WMB rejoins the
mesh to verify the active hash and confirmation status.

## Custom SMP Groups

`smpmgr` supports user-provided plugins that implement proprietary SMP groups.
```
smpmgr --plugin-path=plugins --help
```

See [/plugins](/plugins) for more information and examples.

## Development Quickstart

> Assumes that you've already [setup your development environment](#development-environment-setup).

1. activate [envr](https://github.com/JPhutchins/envr), the environment manager for **bash**, **zsh**, and **PS**:
   ```
   . ./envr.ps1
   ```
2. run `poetry install` when pulling in new changes
3. run `lint` after making changes
4. run `test` after making changes
   - run `e2e` to drive the CLI against SMP servers emulated in QEMU (Linux, needs `qemu-system-arm`)
5. run `build` to build a portable executable bundle at `dist/smpmgr-<git tag>`.  Refer to `portably.py` for details.
6. add library dependencies with `poetry`:
   ```
   poetry add <my_new_dependency>
   ```
7. add test or other development dependencies using [poetry groups](https://python-poetry.org/docs/managing-dependencies#dependency-groups):
   ```
   poetry add -G dev <my_dev_dependency>
   ```

## Development Environment Setup

### Install Dependencies

- poetry >= 2: https://python-poetry.org/docs/#installation

### Create the venv

```
poetry install
```

The `venv` should be installed to `.venv`.

### Activate envr

> [envr](https://github.com/JPhutchins/envr) supports **bash**, **zsh**, and **PS** in Linux, MacOS, and Windows.  If you are using an unsupported shell, you can activate the `.venv` environment manually, use `poetry run` and `poetry shell`, and refer to `envr-default` for useful aliases.

```
. ./envr.ps1
```

### Verify Your Setup

To verify the installation, make sure that all of the tests are passing using these envr aliases:

```
lint
test
```

### Enable the githooks

> The pre-commit hook will run the linters but not the unit tests.

```
git config core.hooksPath .githooks
```

## Package releases

A `vX.Y.Z` tag publishes the wheel and source archive to PyPI. Use
`vX.Y.ZaN`, `vX.Y.ZbN`, or `vX.Y.ZrcN` for TestPyPI. Configure the repository
secrets `PYPI_PROD` and `PYPI_DEV` for the corresponding indexes. The tag also
creates a GitHub release or prerelease with the distributions, Sigstore verification
bundles and portable executables. Publish a compatible `cthingsco-smpclient` to
PyPI before tagging a stable manager release.
