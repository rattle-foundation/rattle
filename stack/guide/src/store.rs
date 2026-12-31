//! Where the app keeps its data. The routes talk to this trait only, so
//! the same app runs on memory (tests, a first try) and on PostgreSQL.
//!
//! A store is used by many requests at once, so it looks after its own
//! sharing: `Memory` with a lock, `Database` with a pool of connections.

use crate::MAX_NOTES;
use std::sync::{Mutex, MutexGuard, PoisonError};

/// A store that failed. The text is for the log, never for the browser.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct StoreError(pub String);

pub trait Store: Send + Sync {
    /// Whether the store can be used now, for `/readyz`.
    fn ping(&self) -> Result<(), StoreError>;
    /// The newest `MAX_NOTES` notes, oldest first.
    fn notes(&self) -> Result<Vec<String>, StoreError>;
    /// Adds a note. Past `MAX_NOTES`, the oldest is dropped.
    fn add_note(&self, text: &str) -> Result<(), StoreError>;
    /// Adds a user. `false` when the name is taken.
    fn add_user(&self, name: &str, hash: &str) -> Result<bool, StoreError>;
    /// The stored password hash of a user.
    fn hash_of(&self, name: &str) -> Result<Option<String>, StoreError>;
}

/// Everything in memory, gone when the program ends.
#[derive(Default)]
pub struct Memory {
    kept: Mutex<Kept>,
}

#[derive(Default)]
struct Kept {
    notes: Vec<String>,
    users: Vec<(String, String)>,
}

impl Memory {
    fn kept(&self) -> MutexGuard<'_, Kept> {
        self.kept.lock().unwrap_or_else(PoisonError::into_inner)
    }
}

impl Store for Memory {
    fn ping(&self) -> Result<(), StoreError> {
        Ok(())
    }

    fn notes(&self) -> Result<Vec<String>, StoreError> {
        Ok(self.kept().notes.clone())
    }

    fn add_note(&self, text: &str) -> Result<(), StoreError> {
        let mut kept = self.kept();
        if kept.notes.len() == MAX_NOTES {
            kept.notes.remove(0);
        }
        kept.notes.push(text.to_string());
        Ok(())
    }

    fn add_user(&self, name: &str, hash: &str) -> Result<bool, StoreError> {
        let mut kept = self.kept();
        if kept.users.iter().any(|(taken, _)| taken == name) {
            return Ok(false);
        }
        kept.users.push((name.to_string(), hash.to_string()));
        Ok(true)
    }

    fn hash_of(&self, name: &str) -> Result<Option<String>, StoreError> {
        Ok(self.kept().users.iter().find(|(user, _)| user == name).map(|(_, hash)| hash.clone()))
    }
}
