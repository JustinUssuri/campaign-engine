# Combat Guide

Grid combat is driven deterministically by `campaign turn do` subcommands (see `campaign turn ops` and `campaign rule <entry>` for SRD 5.2.1 stat blocks).

## Basic Combat Loop
1. **Start Combat**:
   `campaign turn do fight start [--ally Raymond] --enemy "Goblin=Goblin×2"`
   (Pulls official SRD 5.2.1 stat blocks automatically, or accepts inline custom cards.)
2. **Position & Move**:
   `campaign turn do pos Thalia=C4 Goblin-1=F6`
   `campaign turn do go Thalia F5`
3. **Actions, Attacks, Saves & Spells**:
   `campaign turn do attack Thalia Goblin-1 Dagger`
   `campaign turn do save Goblin-1 dex --dc 14 --dmg 3d8 --type acid --half`
   `campaign turn do cast Shield`
4. **Advance Turn / End Combat**:
   `campaign turn do next`
   `campaign turn do fight end`
5. **View Tactical Map**:
   Run `campaign map battle` and open `/maps/battle.html` via `campaign serve` to inspect `.dd2vtt` walls, portals, line of sight, and tokens.
