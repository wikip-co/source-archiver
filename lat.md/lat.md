# source-archiver

Bind the capture to an immutable file and check the extracted text against the intended paper.

## Operating rule

A matching hash establishes byte identity. Check article identity and usable text separately. Keep a local receipt even when sharing is unavailable.

Start at [[src/source_archiver/verify.py#verify]]. See the [system handbook](https://wikip-co.github.io/wikip-research-project/) for handoffs and [component diagrams](https://github.com/wikip-co/source-archiver/tree/main/docs/diagrams) for the local flow.

## Verification

Run an altered-file fixture and a wrong-title fixture. Public sharing needs a separate decision about rights and access.

Follow [[tests/test_verify.py]] for the corresponding check or workflow.

## Explore

Trace one operation across the commands and the component diagrams.

- [[operation|Preserve an evidence copy]]
- [[diagrams|Architecture and behavior]]
- [All components](https://wikip-co.github.io/wikip-research-project/repositories/)
