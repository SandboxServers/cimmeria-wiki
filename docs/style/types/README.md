# Article type layouts

This directory holds the layout pages for the article types the pilot batch uses. A layout page is the contract a drafter, an enricher and a reviewer read before they touch a page of that type. It fixes the names that LR-52, LR-54p and LR-56 build against. It makes no fact claim about the game, the client, the emulator or the seed.

## Pilot types

| Type | Layout page | Namespace | Page status label |
|---|---|---|---|
| Policy and help | [policy-and-help.md](policy-and-help.md) | Project, Help | Current development |
| Game system | [game-system.md](game-system.md) | Main | Cimmeria reconstruction (default) |

Archive source is not in the pilot. Owner decision D-51a defers it; it needs an agent that can fetch archived captures. The other article types of the 55-type set have no layout page yet, and LR-51 stays open for them.

## The interface rule

The names in these pages are an interface. The section headings, the template names, the infobox parameter names, the status and tier labels and the sidecar keys are read by the LR-52, LR-54p and LR-56 work and by the publisher runner. A change to one of them goes through a pull request that the LR-52 and LR-54p reviewers approve. A change to a status or tier label is an owner decision (labels.md, D17).

Every page in this directory has the same nine sections in the same order. The checks are in `tests/unit/test_style_types.py`, which runs through `tools/dev/test.ps1`.
