# Lantern formula cards

These cards were written for this library (not an official document). Each one states the rule, the sign
conventions, and a worked example, because these are the places the chat model has made the same mistake
over and over. Check the worked example against your own numbers.

## Magnetic declination: compass (magnetic) bearing to true bearing

Declination is the angle from true north to magnetic north. Count East declination as positive and West
declination as negative.

True bearing = magnetic bearing + declination (East is +, West is −).
Magnetic bearing = true bearing − declination.

Worked example: declination 4° West (that is −4°), compass bearing 70°. True bearing = 70° + (−4°) = 66°.
Worked example: declination 10° East (+10°), compass bearing 70°. True bearing = 70° + 10° = 80°.

The memory aid "East is least, West is best" is for going from TRUE to MAGNETIC (subtract East, add West).
Going from magnetic (compass) to true is the opposite: add East, subtract West.

## Radio horizon (VHF/UHF line of sight over smooth ground)

Radio waves bend slightly in the atmosphere, so the radio horizon uses the "4/3 earth" factor:
distance to the radio horizon in miles ≈ 1.41 × √(antenna height in feet).
Metric: distance in km ≈ 4.12 × √(antenna height in metres).
For two stations, add the two distances: total ≈ 1.41 × (√h1 + √h2).

The plain geometric horizon (no bending) uses 1.22 instead of 1.41 (3.57 for metres → km). Do not use 1.22 for radio.

Worked example: handheld antenna at 6 ft, repeater antenna at 30 ft.
1.41 × (√6 + √30) = 1.41 × (2.449 + 5.477) = 1.41 × 7.926 ≈ 11.2 miles.
A repeater 25 miles away is well beyond that over flat ground, so direct contact is unlikely unless one
antenna sits on high ground (use height above the surrounding terrain) or conditions are unusual.
Hills, buildings and trees shorten the range.

## Cord of firewood

A full cord is a neatly stacked pile 4 ft high × 4 ft deep × 8 ft long = 128 cubic feet of wood and air.
A "face cord" or "rick" is not a standard unit (often one-third of a cord): ask what is meant.
The weight of a cord is not a fixed conversion: it depends on the species and how dry the wood is.
Figures commonly published for seasoned (air-dried) oak are roughly 3,500 to 4,500 pounds per cord;
green (fresh-cut) wood weighs much more. Treat any pounds-to-cords answer as an estimate and say so.

Worked example: 3 lb per hour around the clock for 30 days = 3 × 24 × 30 = 2,160 lb.
At 3,500 to 4,500 lb per cord that is about 0.5 to 0.6 of a cord per month.

## Bleach for drinking water: how much bleach per gallon or bucket, drops versus teaspoons

Stronger bleach needs FEWER drops: 8.25% bleach takes 6 drops per gallon, 6% takes 8, older 5.25% bleach about 8.
Never scale the drops up for a stronger bleach. If the strength is unknown, ask or check the label.

Drop size varies with the dropper, so drops and teaspoons do not convert exactly. The EPA emergency table itself
implies about 64 drops per teaspoon in its 6% column and about 96 in its 8.25% column. Count drops when you can.

For teaspoons, use the table's own per-gallon rate (clear water; double it for cloudy, coloured or very cold water):
8.25% bleach: 6 drops per gallon, or 1/16 teaspoon per gallon (the table's 4 gallons = 1/4 teaspoon).
6% bleach: 8 drops per gallon, or 1/12 teaspoon per gallon (the table's 4 gallons = 1/3 teaspoon).

Worked example: 5 gallons of clear water with 8.25% bleach = 5 × 6 = 30 drops, or 5 × 1/16 = 5/16 teaspoon
(a little more than 1/4 teaspoon). Then stir, wait 30 minutes, and check for a slight chlorine smell (EPA).

Older guidance disagrees: the 2013 Washington State Dept. of Health sheet in this library lists 1/4 teaspoon per
gallon (1 teaspoon per 5 gallons), about four times the current EPA amount. When they differ, give the current EPA
figure and mention that older sheets list more.
