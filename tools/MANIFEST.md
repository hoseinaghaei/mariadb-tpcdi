# Install DIGen for a fresh run

Offline replay needs only Python 3.12. To generate new data, obtain the
[TPC-DI 1.1.0 toolkit](https://www.tpc.org/TPC_Documents_Current_Versions/download_programs/tools-download-request5.asp?bm_type=TPC-DI&bm_vers=1.1.0&mode=CURRENT-ONLY) from TPC.
Review the TPC and PDGF licence terms before running the generator.
The benchmark driver answers the PDGF prompts automatically.

Extract the complete `Tools` directory under this folder. Check the
capitalization and keep all configuration files, plugins and dictionaries.

```text
tools/
  MANIFEST.md
  Tools/
    DIGen.jar
    PDGF/
      pdgf.jar
      config/
      plugins/
```

Docker builds the generator image with Java 8. No host Java installation
is needed. Return to the [run instructions](../report/REPRODUCE.md).

## Reference SHA-256 digests

| File | SHA-256 |
|---|---|
| `Tools/DIGen.jar` | `39ac04392f0e26dfe939a8836cc5e704fd26bb5acab7fe63ea6ea3c31fb3c2f4` |
| `Tools/PDGF/pdgf.jar` | `a1d50984c5d3b6139180359784ebf3bde07b51a9b95d468c65b5810a834f76fd` |
