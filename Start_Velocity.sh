#!/bin/bash
set -e
cd -- "$(dirname -- "$0")"
exec java -Xms256M -Xmx1G -jar velocity.jar
