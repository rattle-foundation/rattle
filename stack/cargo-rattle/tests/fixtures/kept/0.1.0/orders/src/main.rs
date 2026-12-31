use std::collections::HashMap;

use stock::{Refused, Stock};

struct Order {
    name: String,
    count: u32,
}

/// Reads lines such as `3 apples`.
fn read(text: &str) -> Result<Vec<Order>, String> {
    let mut orders = Vec::new();
    for (at, line) in text.lines().enumerate() {
        let (count, name) = line.trim().split_once(' ').ok_or(format!("line {}: no count", at + 1))?;
        let count = count.parse::<u32>().map_err(|_| format!("line {}: `{}` is no number", at + 1, count))?;
        orders.push(Order { name: name.to_string(), count });
    }
    Ok(orders)
}

fn fill(stock: &mut Stock, orders: &[Order]) -> (Vec<u32>, Vec<Refused>) {
    let mut amounts = vec![];
    let mut refused = vec![];
    for order in orders {
        match stock.take(&order.name, order.count) {
            Ok(price) => amounts.push(money::times(price, order.count)),
            Err(why) => refused.push(why),
        }
    }
    (amounts, refused)
}

fn main() {
    let mut stock = Stock::new();
    stock.put("pears", 4, 60);
    stock.put("apples", 10, 45);
    stock.put("melons", 1, 320);

    println!("{}", read("3 apples\nmany pears").err().unwrap());

    let orders = read("3 apples\n5 pears\n1 melons\n2 plums").unwrap();
    let (amounts, refused) = fill(&mut stock, &orders);
    for why in &refused {
        println!("refused: {}", why);
    }
    println!("cheap: {}", stock.cheap().join(", "));

    let total = money::sum(&amounts).unwrap();
    println!("{:?} is {} cents, the largest {}", amounts, total, amounts.iter().fold(0, |a, b| money::larger(a, *b)));
    if cfg!(feature = "discount") {
        println!("{:>8.2} with the discount", total as f64 * 0.9 / 100.0);
    }

    let mut letters: HashMap<char, usize> = HashMap::new();
    for letter in orders.iter().flat_map(|order| order.name.chars()) {
        *letters.entry(letter).or_insert(0) += 1;
    }
    let mut most: Vec<(char, usize)> = letters.into_iter().collect();
    most.sort_by(|a, b| b.1.cmp(&a.1).then(a.0.cmp(&b.0)));
    println!("{:?}", &most[..3]);
    assert_eq!(money::Cents(total), money::Cents(455));
}
