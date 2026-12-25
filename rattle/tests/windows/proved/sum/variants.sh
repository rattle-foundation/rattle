# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

# False variants of the program, each of which its theorem has to refuse. `edit` and `fails` are those of
# tests/programs/variants.sh.

check_sum() {
    local source=sum/src/main.rt

    edit $source 'sum ≡ total + specs.sum bytes.now }' 'sum ≡ specs.sum bytes.now }'
    fails sum 'a sum that forgets the total' '`add_all`' 'goal returns-clause-fits'

    edit $source '&mut buffer, 4096,' '&mut buffer, 4097,'
    fails sum 'reading more bytes than the buffer has' '`read_all`' 'goal ReadFile-requires' 'count = 4097'

    edit $source '&mut count, 0)' '&mut count, 1)'
    fails sum 'an overlapped argument that is not null' '`read_all`' 'goal ReadFile-requires' 'overlapped = 1'
}
