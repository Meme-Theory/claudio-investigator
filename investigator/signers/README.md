# Signers

Certificates that `investigator/credentials.py` accepts behind a signed label.

| File | Holds | Source |
|---|---|---|
| `C2PA-TRUST-LIST.pem` | authorities whose customers passed the C2PA conformance programme | [c2pa-org/conformance-public](https://github.com/c2pa-org/conformance-public), commit `66f63032dfa8c78d1fb9c8422ec38589ed673488`, 22 December 2026 |
| `C2PA-TSA-TRUST-LIST.pem` | services whose timestamps count, so that a label stays valid after its signer's certificate has expired | the same |
| `generators.pem` | generators that sign with a certificate of their own | files downloaded from them, see below |

The two C2PA lists are by the Coalition for Content Provenance and Authenticity, licensed under
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/), and unchanged.

A certificate shows who signed. Which signers are generators, so that their label settles that a file
was generated, is in `GENERATORS` in `credentials.py`.

## Updating the C2PA lists

Copy both files from the folder `trust-list` of the source, and put the commit and its date in the
table. New music generators on the list also belong in `GENERATORS`, spelled as the organisation in
their certificate.

## Adding a generator's own certificate

1. Download several files from the generator itself, from more than one account if possible.
2. Take the certificate chain out of each. The root must be the same in all of them.
3. Add the root to `generators.pem` with its name, end date and SHA-256, and the organisation named in
   the signing certificate to `GENERATORS`.

| Certificate | Seen in | Signs since |
|---|---|---|
| Producer.ai (Google's Lyria 3) | 51 of 51 files of the dataset [sleeping-ai/Lyria3](https://huggingface.co/datasets/sleeping-ai/Lyria3) | February 2026 |

Producer.ai's labels carry no timestamp. They count until the signing certificate expires, for these
files on 7 February 2027.
