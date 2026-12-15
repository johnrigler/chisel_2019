# Annual Chisel archive maintenance

The approved next archive layout is documented centrally in [Archive layout v2](https://github.com/johnrigler/chisel/blob/main/docs/ARCHIVE_LAYOUT_V2.md). Read it before changing any scanner, renderer, indexer or archive publisher.

Migration is pending, not an assertion about the current physical tree. Root-level ledger custody will use `<coin>/<floor(height/1000)>/<height>/<txid>.<format>` (explicit chain ID for EVM). The annual site's root index will handle positional fragment navigation. Existing links may break during the coordinated cutover. Do not create duplicate live custody trees or introduce independent layout conventions. Preserve original ledger bytes, review collisions, update all consumers and rebuild indexes together. Use main and normal Git history. The cross-year migration preflight is in chisel_2026 Actions.
