# Fixtures

`stamped.png` is one pixel with a signed label. Its signer was made for the test, with a certificate
that ended 20 seconds later, and DigiCert's public timestamp service dated the signature within them.
`stamped.pem` holds the root certificates of both. Used by `tests/test_credentials.py`.
