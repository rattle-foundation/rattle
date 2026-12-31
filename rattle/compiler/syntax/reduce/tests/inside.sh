#!/usr/bin/env bash
# Stands for a fault in a program that has to build: `fault` gets an order's count and a price, what is used
# is declared, a field that is declared gets a value, and each `new` gets as many arguments as it has parameters.
file=$1
has() {
  grep -q -- "$1" "$file"
}
uses() {
  grep -ow -- "$1" "$file" | wc -l
}
has 'struct Order' && has 'fn main' && has 'fault(.*count, .*\([34]\|price\))' || exit 1
# A reference has no default.
grep -A 1 'fn as_ref' "$file" | grep -q '&self.count\|todo!()' || exit 1
# The shop is part of the fault, with its size.
has 'label: u32' && has 'fn new(size: u32)' && has 'Shop::new(5).label' && has 'Shop { label' || exit 1
has 'let label = .*size' || has 'Shop { label: .*size' || exit 1
# `grow` is called by its path, and the macro drops an item that does not parse.
has 'discard!({ fn hidden() { let = ; } })' && has 'fn grow(&self, by: u32' && has 'Shop::grow(&.*, 7' || exit 1
if has 'unused'; then
  has 'Shop::grow(&.*, 7, 8' || exit 1
else
  ! has 'Shop::grow(&.*, 7, 8' || exit 1
fi
for name in note price order this total; do
  [ "$(uses "$name")" != 1 ] || exit 1
done
[ "$(uses long_text)" = 0 ] || has 'fn long_text(' || exit 1
has 'Order { count' || exit 1
if has 'spare'; then
  [ "$(uses 'count: u32')" = 2 ] && has 'Order::new([a-zD].*, [0-9]'
elif has 'fn new( *count: u32)'; then
  has 'Order::new( *[0-9][^,]*)'
else
  ! has 'Order::new' && has 'Order { count: \|let count = '
fi
