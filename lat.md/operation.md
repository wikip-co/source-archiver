# Preserve an evidence copy

The capture command reaches [[src/source_archiver/capture.py#capture_source]].

The selected tiers control which source representation is attempted. Inspect the chosen file, timestamp and metadata together. A publisher print page, a native PDF and a repository copy can have different pagination and wording.

The digest identifies the exact bytes. Store the matching metadata with the archive. A later download creates a different candidate for verification. Reusing offsets across byte revisions can associate a statement with unrelated text.

## Troubleshooting and verification

Run verify with the recorded metadata and request text output in a private directory.

Follow [[src/source_archiver/verify.py#verify]] and [[src/source_archiver/verify.py#read_article]] when a receipt reports the wrong coverage. Test modified bytes, unrelated titles and challenge HTML separately.

If the receipt is valid but the excerpt is missing, compare normalization and coverage before changing the parser. Keep a sharing operation separate. Check access rights and the resulting share URL before including a public copy in a citation.

See [[diagrams|the system views]] and [[lat|the component overview]].
