# Contributing

Thanks for helping. Bug reports, ideas and pull requests are all welcome.

## Reporting a problem
Open an issue with:
- your Fusion build (Help → About) and operating system,
- what you did, what you expected and what happened,
- any messages from Fusion's **Text Commands** window. Create an empty `.debug` file in
  the add-in folder and restart the add-in to get extra detail.

Please don't attach customer files. A small test document or an exported tool library
that shows the problem is ideal.

## Making changes
1. Fork the repository and create a branch.
2. Keep Fusion-independent logic in `core/` (no `adsk` imports), and add or update tests in
   `tests/`.
3. Run the tests: `python3 -m unittest discover -s tests`.
4. If you change anything that touches Fusion, try it in Fusion on a scratch document and
   a scratch library, and say in the pull request what you checked.
5. Open a pull request describing the change and why.

See [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md) for the code layout and known Fusion API
behaviours.
