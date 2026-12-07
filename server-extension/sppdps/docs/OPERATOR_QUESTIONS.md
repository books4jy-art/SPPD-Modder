# Questions for the server operator (answer before implementation)

Answers are needed in writing. Anything marked **blocker** stops the plan until it is answered.

## Authorisation

1. **(blocker)** Do you agree to this test on your server, with the account(s) named below?
2. **(blocker)** Which test account(s) may be used? Are they used by anyone else?
3. Who else must agree, if anyone? For example co-administrators, or whoever owns the server.
4. Is the client your players use one you are entitled to distribute? (We don't modify or supply
   clients. This is only so the test isn't built on something you'd have to withdraw.)

## Server and storage

5. **(blocker)** Which server software and version runs? Upstream SPPDPS (which commit), a fork, or
   something else? Can we see the relevant source, or will you write the backend yourself?
6. **(blocker)** Where are player records stored: database (which), files, memory, or a mix? Is there
   one record per player?
7. **(blocker)** For the test account: what are the exact path and type of the **coins** value?
   A sample record with personal data removed is enough.
8. Can a record be changed **atomically** (transaction or lock) while the server runs?
9. Do game handlers read player data **on every request**, **at login**, or keep it **in memory per
   session**? If cached: can the cache be updated, or must the player be offline?
10. Can the server tell whether a player is online right now (for `isOnline`)?
11. Does the server keep its own backups? How do we restore one record?

## Values and the client

12. What range of coins does your server (and, as far as you know, the client) accept? This sets
    `min` and `max`.
13. Does the server validate or recompute any of these values, e.g. from purchase history? If so,
    could a direct change be undone or flagged?
14. For later stages: how are energy, collection (card id, level, copies) and decks stored? What are
    the server's card ids? Is there a card list file we can use as `catalog_file`?

## Operations and security

15. Will testers connect from other machines? If so, is the server behind HTTPS or a reverse proxy?
    (See SECURITY_AND_ROLLBACK.md about same-host proxies.)
16. Do you use `ENDPOINT_AUTHENTICATION`? Testers will need the header.
17. What limits should the tester token have (accounts, operations, maximum amounts, expiry)?
18. Where should `canvas-data/` live, and who may read the journal and change log?
19. Who performs rollbacks, and how are you reached during the test window?
