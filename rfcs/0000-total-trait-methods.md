- Start date: 2027-01-01
- RFC PR: #1668
- Tracking issue: #1250 (also covers #1490)

# Summary

Allow `#[total]` on a trait's required method, generic or not. The mark is then part of the trait's contract: every impl has to prove that its method ends and doesn't panic, and code that knows only the bound can rely on it. Today each impl says this for itself, and a trait can't ask for it.

# Motivation

This is the example of #1490, shortened:

```rattle
pub trait Shape {
    fn area(&self) -> u32;
}

#[derive(Drop)]
pub struct Endless;

impl Shape for Endless {
    fn area(&self) -> u32 {
        loop {}
    }
}

#[total]
pub fn twice<S: Shape>(shape: &S) -> u32 {
    shape.area().saturating_mul(2)
}
```

In the run that #1490 reports, the crate is proved, `Endless` included. The error comes only where a total function calls `twice` with an `Endless`. If the trait is an interface that others implement, its own crate may have no such call, and then nobody is told. `#[total]` on `area` in the trait is refused: "a trait's method can't say when it ends or panics unless it is `final`; say so on each impl's method".

A `spec` with `total` on the trait's method does refuse `Endless` at its impl. But then no impl may keep its own `#[total]`, and it doesn't work for #1250, where the method is generic and its bound would need the `spec`:

```rattle
pub trait Sink {
    fn put(&mut self, byte: u8);
}

pub trait Write {
    fn write<K: Sink>(&self, sink: &mut K);
}

pub fn write_twice<W: Write, K: Sink>(value: &W, sink: &mut K)
    total_if { ⊤ }
    panics_only_if { ⊥ }
{
    value.write(sink);
    value.write(sink);
}
```

Nothing here can say that `write` ends for every `W`. Serializers, parsers and template engines all have this form.

# Guide-level explanation

Write the mark on the trait's method:

```rattle
pub trait Shape {
    #[total]
    fn area(&self) -> u32;
}
```

Now `Endless` is refused at its impl, with an error such as "`Shape` says that `area` is total, but `Endless::area` may run forever or panic". A `Square` whose `area` ends needs no mark of its own. `twice` stays as it is, and its callers no longer have to show anything about `area`.

With `#[total]` on both `put` and `write`, `write_twice` should be provable as it stands above.

| Question | Answer |
|---|---|
| What does the mark promise? | What it does on a function: the method ends and doesn't panic, if the methods of its own bounds do |
| Who proves it? | Each impl, for its own method |
| May an impl still write `#[total]`? | Yes. It changes nothing |
| May a total function call the method through a type parameter? | Yes. It has nothing to show for the method itself, only for the methods of the method's own bounds that their trait doesn't mark. If `Sink` doesn't mark `put`, a caller of `write` still owes that `put` ends |
| And through `&dyn Shape`? | As today, with `CallsEnd`. See question 4 |
| Can the method do IO? | None of its own, as in all total code. What `REFERENCE.md` allows there stays allowed: a foreign function whose axiom says that it returns, and IO through a value that the method is passed |

# Reference-level explanation

None of this has been tried. It comes from reading the sources at `47a8ca4`. Only the behaviour of the example in #1490 was run, by others.

## What an impl may assume

| Bound | May the body rely on its methods ending? |
|---|---|
| The method's own, as `K: Sink` | Yes, as in any `#[total]` function |
| The impl's, as `T: Write` in `impl<T: Write> Write for Vec<T>` | Only for methods that their trait marks `#[total]` |

Someone who calls through `W: Write` doesn't see the bounds of the impl behind it, so nobody could show that those methods end. The impl for `Vec<T>` is fine, because `Write` itself marks `write`. An impl that calls an unmarked method of `T` is refused, and the error should name that method. This is the one difference from a `#[total]` that the impl writes itself, which may assume both kinds.

If the method has a `requires`, the promise holds for calls that meet it.

## Who owes it

Every impl: one that writes the method, one that a derive or a macro makes, and one that passes the call on, such as `impl<T: Shape> Shape for Box<T>`.

On an impl's method, `#[partial]`, `total_if` and `panics_only_if` are refused if the trait has the mark. `prove` refuses them, and a plain build doesn't look at them. See "What still builds".

## Where the mark stays refused

- Beside a `spec`, which already says when the method ends.
- In an `unsafe trait`, and on an `async fn`, for now.

`total_if` and `panics_only_if` stay refused on a trait's method. A crate's `#![total]` doesn't mark a trait's required methods, since that would change what existing crates ask of their impls.

## Default methods

Here the mark already has a meaning. A default body may be `#[total]` today. An impl that inherits it gets the mark if the methods it rests on have theirs, and an impl that overrides it owes nothing.

If the same word is a promise on a required method, it should be one here too. So this RFC proposes:

- The body is proved from the trait's marked methods alone. If it calls an unmarked required method, it is refused until that one is marked too.
- An override owes the promise like any other impl.

This changes code that compiles today. A text search finds six such methods in this repository, all in tests, and none in the library. Three of them (`Source::skip`, `Walk::finish` and `T::one`) call a required method with no mark, and a fourth, `Finish::finish`, drops `self`. See questions 1 and 2.

## Recursion

The trait's promise is not an axiom. At a known type it is that impl's own proof. So:

- A method that calls itself needs a size, as today.
- A circle stays refused. If `put` of some sink calls `write` with itself as the sink, then `write` ends only if `put` does, and `put` can't use the trait's promise about itself.

## In the logic

A bound already has `m-total_if` and `m-allows` for a method `m`. The mark could be a law about each of the two, which every impl proves and every user of the bound gets. For a generic method, the law also has to range over when the methods of its own bounds end, which `Picked.antt` and `GenericMethod.antt` can already state for an impl's mark.

One limit of today stays: in a total function, a bound's generic method can't be given a bound that has a generic method too (`total_generic` in `proof-terms/tests/unsupported/bounds`).

## Steps

1. Required methods that aren't generic, with the error at the impl. This settles #1490.
2. Generic required methods. This settles #1250.
3. Default methods, as question 1 is answered.

Each step updates `GUIDE.md`, `REFERENCE.md` and the README of `statements`, and turns the `GuaranteeOnTrait` case for `#[total]` into an accepted one. Tests should cover each row of the tables above, an impl that calls an unmarked method of its own bound, and the circle between `put` and `write`.

## What still builds

| Step | Does code that builds today still build? | Does a crate that is proved today stay proved? |
|---|---|---|
| 1 and 2 | Yes | Yes. `prove` refuses the mark on a required method today, so no proved crate has it |
| 3 | Yes, if `statements` raises the new errors, as it does today's | Not always, see below |

As I read the sources, only the steps `contracts` and `theorem` reach the errors of `statements`, and `cargo rattle build` runs neither. So `#[partial]`, `total_if` or `panics_only_if` on an impl's method would stop only `prove`, as an override that isn't total does. The implementation has to keep it so, with a test that builds such an impl.

After step 3, a proof can stop passing in three cases, which the release notes have to name:

- an override of a marked default that isn't total,
- an override with `#[partial]`, `total_if` or `panics_only_if`,
- a marked default that calls an unmarked required method.

Steps 1 and 2 can therefore come in any 0.1.x. Step 3 doesn't need to hold them up.

No trait of the library gets the mark here. Each would be a change of its own, because it may break impls elsewhere.

# Soundness and the trusted base

Nothing new should be trusted. The promise is one more goal for each impl, like a trait's `ensures`.

Two mistakes would let a false proof pass, and both need a test that is refused:

- An impl assumes something about its own bounds that its callers never see.
- An impl's proof uses the trait's promise about the method that it is proving.

`THREAT_MODEL_DETAILS.md` says that a generic function's `#[total]` "holds only if its bounds' methods have that mark". That needs a sentence on methods whose trait has it.

# Drawbacks

- Adding the mark to a published trait breaks impls that don't meet it, and removing it breaks callers. An author has to decide early.
- One impl that needs IO, or that may panic, keeps the mark off the method for all.
- For default methods, an existing mark gets a stronger meaning.

# Alternatives

| Design | Why not |
|---|---|
| Do nothing | `spec` covers methods that aren't generic, with the limits above. For generic ones there is no way |
| Ask at the bound, as in `S: total Shape` | A `#[total]` function already asks this of its callers. `Endless` would still pass at its impl |
| Mark the whole trait | Many traits have one method that does IO beside others that don't |
| Make each impl repeat the mark | The error would be as early, but a derived impl has no place for it, and it adds no information |
| A `spec` in a generic bound | It says more and is a larger change. It can come later, and this doesn't stand in its way |

# Prior art

- Creusot has `#[check(terminates)]` on a trait's method, and an impl has to repeat it: "Expected `f` to be `#[check(terminates)]` as specified by the trait declaration". It checks an impl's method with the bounds from the trait's definition, for the reason given above. It looks for recursion through a trait where the type is known, and it doesn't let a trait name itself in its methods' bounds.
- Dafny: an overriding method's `decreases` has to be smaller than or equal to that of the trait's method, so the trait bounds every implementation.
- Verus: its guide says that the check of executable functions assumes that all callees end, "so it should be treated as a lint, not a complete guarantee of termination".
- Rust's open RFC 3762 on const traits lets each impl choose whether it is `const`, and a `[const]` bound asks for it. That is the second alternative. A default body there has to meet the rules of a `const fn`. Dropping a generic value needs a bound of its own, `[const] Destruct`, which is question 2 here.

# Unresolved questions

To settle here:

1. May `#[total]` on a default method change its meaning as proposed? The other way is to keep today's meaning there, so that one word means two things within a trait. If it changes, when? No code stops building, but a proof may need work. So it could come in a 0.1.x with a line in the release notes, or wait for 0.2.
2. A method that takes `self` by value may drop it. In `impl<T: Drop> Finish for Holder<T>`, that runs the drop of `T`, which no trait promises to end, so the rule above refuses the impl. Is that acceptable at first, or should the promise depend on the drop of `Self`?
3. Should `#[never_panics]` get the same rules at once? Nothing seems to speak against it.

Can wait for the implementation:

4. If a trait marks every method that `CallsEnd` covers, could each `&dyn` of it give `CallsEnd` with no proof by the caller?
5. Recursion through another impl. A `Tree` that holds a `Box<Tree>` may call `write` of `impl<T: Write> Write for Box<T>`, which calls `write` of `Tree` again. What size would show that this ends?
6. `unsafe` traits and `async` methods.

# Revisions

- 2027-01-01: first draft.
- 2027-01-01: what still builds after each step, and narrower answers on calls and on IO.
