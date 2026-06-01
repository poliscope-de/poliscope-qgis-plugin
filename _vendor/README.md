# Vendored dependencies

Third-party packages bundled with the plugin because they are not part of the
QGIS Python runtime. Imported via `sys.path` insertion in
`api/poliscopeAPI.py` — do not edit the vendored sources by hand.

## truststore 0.10.4

Pure-Python library (MIT, by Seth Michael Larson) that validates TLS
certificates against the operating system trust store instead of the bundled
`certifi` bundle. Used so corporate TLS-inspection proxies — whose root CA is
already trusted by the OS — don't break the API connection.

Requires Python >= 3.10; on older QGIS runtimes the client falls back to the
stdlib default SSL context.

Obtained with:

    pip download truststore==0.10.4 --no-deps

To update: re-download, extract the wheel into `truststore/`, and keep `LICENSE`.
