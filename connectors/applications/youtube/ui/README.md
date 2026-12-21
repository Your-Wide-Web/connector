# YouTube application UI

This folder will hold the YouTube application's custom user interface: browse,
search and watch videos, and save them for offline use.

It is not implemented yet. When it is, it will be served from the
application's own Firecracker microVM (with the network exit the user picked:
local, VPN or proxy), not by Sediment's main UI. The app's user data
(accounts, history, likes, subscriptions) will live in the app's own SQLite
database, never in the `.sediment` file. See docs/concepts.md.
