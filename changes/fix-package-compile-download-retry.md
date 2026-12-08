kind: fixed
reason: handover task package-compile-download-retry: a CTAN mirror served a truncated TeX Live installer and slidemage-citation-chicago's compile check on main failed with "gzip: stdin: unexpected end of file"

.github/workflows/package-compile.yml: the download and unpacking of install-tl-unx.tar.gz move into the retry loop of
the TeX Live install (four tries; each goes through mirror.ctan.org again, which picks another mirror; the previous
try's files are removed first). Before, only install-tl and tlmgr were retried.

NEW: The compile check of theme and citation format repositories survives a broken download mirror.
- A truncated TeX Live installer from one mirror no longer fails the check: the download is tried again.
