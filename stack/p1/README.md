# Stack p1 fixtures (WB-16)

Synthetic test data only. These files exist to prove Bucket write isolation (Record namespace
3022 only) on the throwaway stack. Nothing here is canon, lore or an official record, and no
result from them is a launch gate.

- `Bucket_ability_record.json`: the schema for the Bucket table `ability_record` (Bucket
  namespace 9592). Bucket creates the table `bucket__ability_record` from it. The page
  `_page_id` column is added by Bucket and must not appear in the schema.
- `Module_RecordStore.lua`: the module `Module:RecordStore`. Its `put` function writes one
  row per `#invoke` from the arguments `id`, `name`, `tier` and `cooldown`.

Both files are written to the wiki by the sync bot (`Bucket:ability_record` and
`Module:RecordStore`) in `tests/contract/test_bucket_isolation.py`, not by hand.