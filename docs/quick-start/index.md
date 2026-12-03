# Quickstart guide

This guide gets a single Valkey {{valkey_version}} server running and checks that you can connect to it. It takes a few minutes.

For all installation options and supported operating systems, see [Install Valkey](../installation.md).

## Prerequisites

* A [supported Linux distribution](../installation.md) on x86_64 or ARM64, or a host with Docker installed
* A user with `sudo` privileges
* No Redis installed on the same host. Valkey and Redis packages conflict with each other.

## Install and start Valkey

=== "Debian / Ubuntu"

    1. Install `percona-release`:

        ```{.bash data-prompt="$"}
        $ sudo apt update
        $ sudo apt install -y wget gnupg2 lsb-release
        $ wget https://repo.percona.com/apt/percona-release_latest.$(lsb_release -sc)_all.deb
        $ sudo dpkg -i percona-release_latest.$(lsb_release -sc)_all.deb
        ```

    2. Enable the Valkey repository and install Valkey:

        ```{.bash data-prompt="$"}
        $ sudo percona-release enable {{ valkey_repo }} release
        $ sudo apt update
        $ sudo apt install percona-valkey-server
        ```

        The installation enables and starts the `valkey-server` service.

    3. Check the service:

        ```{.bash data-prompt="$"}
        $ sudo systemctl status valkey-server
        ```

=== "RHEL-based distributions"

    Use these steps on Oracle Linux, Rocky Linux, Alma Linux, and Amazon Linux 2023.

    1. Install `percona-release`:

        ```{.bash data-prompt="$"}
        $ sudo yum install https://repo.percona.com/yum/percona-release-latest.noarch.rpm
        ```

    2. Enable the Valkey repository and install Valkey:

        ```{.bash data-prompt="$"}
        $ sudo percona-release enable {{ valkey_repo }} release
        $ sudo yum install percona-valkey
        ```

    3. Start the service, enable it at boot, and check it:

        ```{.bash data-prompt="$"}
        $ sudo systemctl enable --now valkey@default
        $ sudo systemctl status valkey@default
        ```

=== "Docker"

    1. Start a Valkey container and expose the default port:

        ```{.bash data-prompt="$"}
        $ docker run -d --name valkey -p 6379:6379 percona/valkey:latest
        ```

    2. Check that the container is running:

        ```{.bash data-prompt="$"}
        $ docker ps --filter name=valkey
        ```

    In the next section, run `valkey-cli` inside the container by adding `docker exec -it valkey` before each command. For example: `docker exec -it valkey valkey-cli ping`.

    For hardened images, version tags and persistent storage, see [Run in Docker](../installation/install-docker.md).

## Connect to Valkey

1. Check that the server responds:

    ```{.bash data-prompt="$"}
    $ valkey-cli ping
    ```

    ??? example "Expected output"

        ```text
        PONG
        ```

2. Start an interactive session:

    ```{.bash data-prompt="$"}
    $ valkey-cli
    ```

3. Store a key and read it back:

    ```{.text .no-copy}
    127.0.0.1:6379> SET greeting "Hello, Valkey"
    OK
    127.0.0.1:6379> GET greeting
    "Hello, Valkey"
    ```

4. Type `exit` to leave the session.

For more connection options, see [Connect to Valkey](../installation/connect.md).

## Next steps

* [Migrate from Redis to Valkey](../migration-guide/migration.md)
* Read the [Valkey documentation](https://valkey.io/topics/) for guides on persistence, replication, security and other topics
* See the [Valkey command reference](https://valkey.io/commands/)
* [Get help from Percona](../get-help.md)
