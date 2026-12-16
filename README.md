# Percona Packages for Valkey documentation

This documentation covers the instructions how to install Valkey from Percona packages. To learn more about Valkey, read the official [Valkey documentation](https://valkey.io/docs/).

## Contributing

For how to contribute to documentation, read the [Contributing guide](CONTRIBUTING.md).

## Release notes

Release notes for new Valkey server releases are drafted automatically. Every Monday the [`Sync Valkey release notes`](.github/workflows/release-notes-sync.yml) workflow checks the [Valkey releases](https://github.com/valkey-io/valkey/releases). For each release that has no page in `docs/release-notes/` yet, it generates a page from [the template](.github/release-notes/template.md), adds it to the release notes index and the site navigation, and opens a pull request for review. The PR links to the upstream release notes at the top so they can be compared while reviewing.

Upstream is only read, never written to. Valkey modules, such as valkey-search, are not tracked. For settings, skipping a release and running it by hand, see [Release notes from upstream](CONTRIBUTING.md#release-notes-from-upstream) in the Contributing guide.

## License

Percona Packages for Valkey documentation is licensed under the [Creative Commons Attribution-ShareAlike 4.0 International license](https://creativecommons.org/licenses/by-sa/4.0/).
