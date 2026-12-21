# raw/

Put your own vendor documents here (reference manual chapters, datasheets, errata
sheets, application notes) as text or markdown. Start with one or two chapters you
actually use, not the whole 1,700-page manual.

Put the document name, revision and page range at the top of each file. The agent
cites those pages on every number it writes.

Everything in raw/ is ignored by git. Vendor documents are copyrighted: do not
commit or redistribute them.

Tip: `pdftotext -layout -f 216 -l 233 manual.pdf rcc.txt` extracts a page range.
