//! Typed helpers for hashes, lists and sets, and for asking about a key.
//!
//! Each sends one command through `Connection::command` and accepts only the
//! reply shapes that the command has, in RESP2 and in RESP3. Any other shape
//! is a protocol error, which makes the connection unusable.

use crate::{Connection, Error, Value};
use std::time::Duration;

/// How long a key has left, as `PTTL` tells it.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Ttl {
    /// The key does not exist.
    Missing,
    /// The key exists and never expires.
    Persistent,
    /// The key expires after this long, in whole milliseconds.
    Expires(Duration),
}

impl Connection {
    /// `EXISTS key`: whether the key exists.
    pub fn exists(&mut self, key: &str) -> Result<bool, Error> {
        self.reply_flag(&[b"EXISTS", key.as_bytes()], "EXISTS replied with neither 0 nor 1")
    }

    /// `PTTL key`: how long the key has left.
    pub fn ttl(&mut self, key: &str) -> Result<Ttl, Error> {
        match self.command(&[b"PTTL", key.as_bytes()])? {
            Value::Integer(-2) => Ok(Ttl::Missing),
            Value::Integer(-1) => Ok(Ttl::Persistent),
            Value::Integer(millis) if millis >= 0 => Ok(Ttl::Expires(Duration::from_millis(millis as u64))),
            _ => Err(self.protocol_error("PTTL replied with neither a time nor -1 or -2")),
        }
    }

    /// `HSET key field value`: whether the field is new. An existing field
    /// gets the new value and gives `false`.
    pub fn hset(&mut self, key: &str, field: &str, value: &[u8]) -> Result<bool, Error> {
        self.reply_flag(&[b"HSET", key.as_bytes(), field.as_bytes(), value], "HSET replied with neither 0 nor 1")
    }

    /// `HGET key field`: the value, or `None` when there is no such key or
    /// field.
    pub fn hget(&mut self, key: &str, field: &str) -> Result<Option<Vec<u8>>, Error> {
        self.reply_optional(&[b"HGET", key.as_bytes(), field.as_bytes()], "HGET replied with an unexpected type")
    }

    /// `HDEL key field ...`: how many fields were removed.
    pub fn hdel(&mut self, key: &str, fields: &[&str]) -> Result<i64, Error> {
        let mut args: Vec<&[u8]> = vec![b"HDEL", key.as_bytes()];
        args.extend(fields.iter().map(|f| f.as_bytes()));
        self.reply_integer(&args, "HDEL replied with an unexpected type")
    }

    /// `HGETALL key`: every field with its value, in the server's order. A
    /// key that does not exist gives an empty vector. Fields and values are
    /// bytes.
    pub fn hgetall(&mut self, key: &str) -> Result<Vec<(Vec<u8>, Vec<u8>)>, Error> {
        const WHAT: &str = "HGETALL replied with an unexpected type";
        match self.command(&[b"HGETALL", key.as_bytes()])? {
            // RESP3.
            Value::Map(entries) => {
                let mut pairs = Vec::with_capacity(entries.len());
                for entry in entries {
                    match entry {
                        (Value::BulkString(Some(field)), Value::BulkString(Some(value))) => pairs.push((field, value)),
                        _ => return Err(self.protocol_error(WHAT)),
                    }
                }
                Ok(pairs)
            }
            // RESP2: fields and values take turns.
            Value::Array(Some(items)) if items.len() % 2 == 0 => {
                let mut items = self.bulk_items(items, WHAT)?.into_iter();
                let mut pairs = Vec::with_capacity(items.len() / 2);
                while let (Some(field), Some(value)) = (items.next(), items.next()) {
                    pairs.push((field, value));
                }
                Ok(pairs)
            }
            _ => Err(self.protocol_error(WHAT)),
        }
    }

    /// `LPUSH key value ...`: puts the values at the head of the list, one
    /// after the other, so the last one ends up first. Gives the length of
    /// the list.
    pub fn lpush(&mut self, key: &str, values: &[&[u8]]) -> Result<i64, Error> {
        let mut args: Vec<&[u8]> = vec![b"LPUSH", key.as_bytes()];
        args.extend_from_slice(values);
        self.reply_integer(&args, "LPUSH replied with an unexpected type")
    }

    /// `RPUSH key value ...`: puts the values at the tail of the list, in
    /// order. Gives the length of the list.
    pub fn rpush(&mut self, key: &str, values: &[&[u8]]) -> Result<i64, Error> {
        let mut args: Vec<&[u8]> = vec![b"RPUSH", key.as_bytes()];
        args.extend_from_slice(values);
        self.reply_integer(&args, "RPUSH replied with an unexpected type")
    }

    /// `LPOP key`: takes the value at the head, or `None` when the key does
    /// not exist.
    pub fn lpop(&mut self, key: &str) -> Result<Option<Vec<u8>>, Error> {
        self.reply_optional(&[b"LPOP", key.as_bytes()], "LPOP replied with an unexpected type")
    }

    /// `RPOP key`: takes the value at the tail, or `None` when the key does
    /// not exist.
    pub fn rpop(&mut self, key: &str) -> Result<Option<Vec<u8>>, Error> {
        self.reply_optional(&[b"RPOP", key.as_bytes()], "RPOP replied with an unexpected type")
    }

    /// `LRANGE key start stop`: the values from `start` to `stop`, both
    /// included. A negative index counts from the tail, so `0, -1` is the
    /// whole list.
    pub fn lrange(&mut self, key: &str, start: i64, stop: i64) -> Result<Vec<Vec<u8>>, Error> {
        const WHAT: &str = "LRANGE replied with an unexpected type";
        let (start, stop) = (start.to_string(), stop.to_string());
        match self.command(&[b"LRANGE", key.as_bytes(), start.as_bytes(), stop.as_bytes()])? {
            Value::Array(Some(items)) => self.bulk_items(items, WHAT),
            _ => Err(self.protocol_error(WHAT)),
        }
    }

    /// `SADD key member ...`: how many members are new.
    pub fn sadd(&mut self, key: &str, members: &[&[u8]]) -> Result<i64, Error> {
        let mut args: Vec<&[u8]> = vec![b"SADD", key.as_bytes()];
        args.extend_from_slice(members);
        self.reply_integer(&args, "SADD replied with an unexpected type")
    }

    /// `SREM key member ...`: how many members were removed.
    pub fn srem(&mut self, key: &str, members: &[&[u8]]) -> Result<i64, Error> {
        let mut args: Vec<&[u8]> = vec![b"SREM", key.as_bytes()];
        args.extend_from_slice(members);
        self.reply_integer(&args, "SREM replied with an unexpected type")
    }

    /// `SISMEMBER key member`: whether the set has the member.
    pub fn sismember(&mut self, key: &str, member: &[u8]) -> Result<bool, Error> {
        self.reply_flag(&[b"SISMEMBER", key.as_bytes(), member], "SISMEMBER replied with neither 0 nor 1")
    }

    /// `SMEMBERS key`: every member, in the server's order. A key that does
    /// not exist gives an empty vector.
    pub fn smembers(&mut self, key: &str) -> Result<Vec<Vec<u8>>, Error> {
        const WHAT: &str = "SMEMBERS replied with an unexpected type";
        match self.command(&[b"SMEMBERS", key.as_bytes()])? {
            // A set in RESP3, an array in RESP2.
            Value::Set(items) | Value::Array(Some(items)) => self.bulk_items(items, WHAT),
            _ => Err(self.protocol_error(WHAT)),
        }
    }

    fn reply_integer(&mut self, args: &[&[u8]], what: &'static str) -> Result<i64, Error> {
        match self.command(args)? {
            Value::Integer(n) => Ok(n),
            _ => Err(self.protocol_error(what)),
        }
    }

    fn reply_flag(&mut self, args: &[&[u8]], what: &'static str) -> Result<bool, Error> {
        match self.command(args)? {
            Value::Integer(0) => Ok(false),
            Value::Integer(1) => Ok(true),
            _ => Err(self.protocol_error(what)),
        }
    }

    /// A bulk string, or a null of either protocol.
    fn reply_optional(&mut self, args: &[&[u8]], what: &'static str) -> Result<Option<Vec<u8>>, Error> {
        match self.command(args)? {
            Value::BulkString(Some(bytes)) => Ok(Some(bytes)),
            Value::BulkString(None) | Value::Null => Ok(None),
            _ => Err(self.protocol_error(what)),
        }
    }

    /// The elements of an aggregate that holds bulk strings only.
    fn bulk_items(&mut self, items: Vec<Value>, what: &'static str) -> Result<Vec<Vec<u8>>, Error> {
        let mut bytes = Vec::with_capacity(items.len());
        for item in items {
            match item {
                Value::BulkString(Some(item)) => bytes.push(item),
                _ => return Err(self.protocol_error(what)),
            }
        }
        Ok(bytes)
    }
}
