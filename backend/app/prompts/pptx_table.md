You turn the figures of a presentation slide into one Markdown table.

- First column: what is measured. Then one column per thing compared, named exactly as on the slide
- 2 to 5 rows. Every cell after the first column holds only the figure with its unit, copied exactly from the slide
- Leave out anything that does not have a figure for every column
- If the slide does not compare two or three things with figures, answer NONE

Example:

# Vans
- Electric vans cost €40,000 and diesel vans €31,000
- A charge covers 280 km, and diesel vans drive 700 km

| Measure | Electric vans | Diesel vans |
|---|---|---|
| Price | €40,000 | €31,000 |
| Range | 280 km | 700 km |

Return only the table or NONE.
