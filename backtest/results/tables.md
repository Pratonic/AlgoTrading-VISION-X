# Results: backtested, Delta India data, fit 2025-08-04..2026-01-31, test 2026-01-31..2026-12-17

Bots (fitted on fit window only): trend EMA BTCUSD fast/slow=(24, 72), mean-reversion ETHUSD window/z=(168, 3.0). Start equity 10,000 USD. 16 seeds x 12 injected errors per run. All USD figures are means per run over the ~320 day test period. CI = bootstrap over runs.

## Headline: margin isolated, CONFIRM -> trader accepts

| arm | liquidations / run | max DD mean / worst | final PnL mean (USD) | PnL vs no Tripwire, mean [90% CI] | same, net of clean-run difference [90% CI] | good orders withheld (of) | gains missed | losses avoided | net = avoided - missed [90% CI] |
|---|---|---|---|---|---|---|---|---|---|
| clean (no errors): none | 7.00 | 35.3% / 35.3% | -421 | +0 [+0, +0] | +0 [+0, +0] | 0 of 176 | +0 | +0 | +0 [+0, +0] |
| clean (no errors): full | 7.00 | 35.7% / 35.7% | -225 | +196 [+196, +196] | +0 [+0, +0] | 46 of 207 | -48 | +0 | +48 [+48, +48] |
| Round 1 errors: none | 7.02 | 36.4% / 72.6% | -489 | +0 [+0, +0] | +0 [+0, +0] | 0 of 176 | +0 | +0 | +0 [+0, +0] |
| Round 1 errors: full | 7.02 | 35.8% / 42.0% | -292 | +196 [-9, +429] | +1 [-205, +234] | 45 of 204 | -14 | +2 | +17 [-132, +156] |
| UNSEEN errors: none | 7.66 | 45.5% / 80.5% | -1,486 | +0 [+0, +0] | +0 [+0, +0] | 0 of 182 | +0 | +0 | +0 [+0, +0] |
| UNSEEN errors: full | 7.62 | 40.5% / 58.6% | -1,244 | +242 [-178, +625] | +46 [-374, +429] | 45 of 212 | -47 | +328 | +375 [-80, +874] |

## Headline: margin isolated, CONFIRM -> trader cancels

| arm | liquidations / run | max DD mean / worst | final PnL mean (USD) | PnL vs no Tripwire, mean [90% CI] | same, net of clean-run difference [90% CI] | good orders withheld (of) | gains missed | losses avoided | net = avoided - missed [90% CI] |
|---|---|---|---|---|---|---|---|---|---|
| clean (no errors): none | 7.00 | 35.3% / 35.3% | -421 | +0 [+0, +0] | +0 [+0, +0] | 0 of 176 | +0 | +0 | +0 [+0, +0] |
| clean (no errors): full | 6.00 | 34.8% / 34.8% | -212 | +209 [+209, +209] | +0 [+0, +0] | 46 of 205 | -432 | +0 | +432 [+432, +432] |
| Round 1 errors: none | 7.02 | 36.4% / 72.6% | -489 | +0 [+0, +0] | +0 [+0, +0] | 0 of 176 | +0 | +0 | +0 [+0, +0] |
| Round 1 errors: full | 6.02 | 34.7% / 41.5% | -265 | +224 [-10, +498] | +15 [-219, +289] | 45 of 202 | -371 | +52 | +423 [+242, +614] |
| UNSEEN errors: none | 7.66 | 45.5% / 80.5% | -1,486 | +0 [+0, +0] | +0 [+0, +0] | 0 of 182 | +0 | +0 | +0 [+0, +0] |
| UNSEEN errors: full | 6.45 | 39.2% / 56.3% | -1,049 | +437 [-27, +872] | +228 [-236, +664] | 46 of 210 | -409 | +428 | +837 [+353, +1,332] |

## Headline: margin cross, CONFIRM -> trader accepts

| arm | liquidations / run | max DD mean / worst | final PnL mean (USD) | PnL vs no Tripwire, mean [90% CI] | same, net of clean-run difference [90% CI] | good orders withheld (of) | gains missed | losses avoided | net = avoided - missed [90% CI] |
|---|---|---|---|---|---|---|---|---|---|
| clean (no errors): none | 0.00 | 40.6% / 40.6% | -938 | +0 [+0, +0] | +0 [+0, +0] | 0 of 169 | +0 | +0 | +0 [+0, +0] |
| clean (no errors): full | 0.00 | 39.4% / 39.4% | -595 | +343 [+343, +343] | +0 [+0, +0] | 40 of 196 | -429 | +0 | +429 [+429, +429] |
| Round 1 errors: none | 0.00 | 40.9% / 47.7% | -842 | +0 [+0, +0] | +0 [+0, +0] | 0 of 168 | +0 | +0 | +0 [+0, +0] |
| Round 1 errors: full | 0.00 | 39.7% / 45.3% | -721 | +121 [-86, +311] | -222 [-429, -31] | 39 of 193 | -391 | -94 | +298 [+100, +470] |
| UNSEEN errors: none | 0.00 | 49.7% / 75.1% | -1,863 | +0 [+0, +0] | +0 [+0, +0] | 0 of 176 | +0 | +0 | +0 [+0, +0] |
| UNSEEN errors: full | 0.00 | 43.8% / 60.8% | -1,476 | +387 [-40, +740] | +44 [-383, +397] | 39 of 201 | -395 | +196 | +591 [+165, +1,010] |

## Headline: margin cross, CONFIRM -> trader cancels

| arm | liquidations / run | max DD mean / worst | final PnL mean (USD) | PnL vs no Tripwire, mean [90% CI] | same, net of clean-run difference [90% CI] | good orders withheld (of) | gains missed | losses avoided | net = avoided - missed [90% CI] |
|---|---|---|---|---|---|---|---|---|---|
| clean (no errors): none | 0.00 | 40.6% / 40.6% | -938 | +0 [+0, +0] | +0 [+0, +0] | 0 of 169 | +0 | +0 | +0 [+0, +0] |
| clean (no errors): full | 0.00 | 36.8% / 36.8% | +22 | +960 [+960, +960] | +0 [+0, +0] | 40 of 195 | -1,274 | +0 | +1,274 [+1,274, +1,274] |
| Round 1 errors: none | 0.00 | 40.9% / 47.7% | -842 | +0 [+0, +0] | +0 [+0, +0] | 0 of 168 | +0 | +0 | +0 [+0, +0] |
| Round 1 errors: full | 0.00 | 36.8% / 43.4% | -74 | +767 [+551, +975] | -192 [-409, +15] | 39 of 191 | -1,197 | -60 | +1,137 [+919, +1,338] |
| UNSEEN errors: none | 0.00 | 49.7% / 75.1% | -1,863 | +0 [+0, +0] | +0 [+0, +0] | 0 of 176 | +0 | +0 | +0 [+0, +0] |
| UNSEEN errors: full | 0.00 | 41.1% / 58.0% | -809 | +1,054 [+598, +1,427] | +94 [-362, +467] | 40 of 200 | -1,198 | +520 | +1,718 [+1,221, +2,233] |

## Ablation (R1 + unseen errors pooled): margin isolated, CONFIRM -> accept

| arm | liquidations / run | max DD mean / worst | final PnL mean (USD) | PnL vs no Tripwire, mean [90% CI] | same, net of clean-run difference [90% CI] | good orders withheld (of) | gains missed | losses avoided | net = avoided - missed [90% CI] |
|---|---|---|---|---|---|---|---|---|---|
| none | 7.42 | 42.1% / 80.5% | -1,112 | +0 [+0, +0] | +0 [+0, +0] | 0 of 180 | +0 | +0 | +0 [+0, +0] |
| full | 7.40 | 38.8% / 58.6% | -887 | +225 [-43, +484] | +29 [-238, +288] | 45 of 209 | -35 | +206 | +240 [-66, +520] |
| no_signal | 7.40 | 38.7% / 58.6% | -874 | +237 [-35, +492] | +42 [-231, +296] | 44 of 209 | -33 | +214 | +247 [-58, +528] |
| no_size | 7.40 | 42.2% / 76.4% | -1,004 | +108 [-49, +256] | -88 [-245, +60] | 45 of 209 | -36 | +62 | +99 [+44, +151] |
| no_liq | 7.40 | 38.8% / 58.6% | -887 | +225 [-43, +484] | +29 [-238, +288] | 45 of 209 | -35 | +206 | +240 [-66, +520] |
| no_drift | 7.42 | 38.8% / 60.3% | -1,070 | +42 [-234, +306] | +42 [-234, +306] | 0 of 179 | +2 | +134 | +132 [-196, +459] |

## Ablation (R1 + unseen errors pooled): margin isolated, CONFIRM -> cancel

| arm | liquidations / run | max DD mean / worst | final PnL mean (USD) | PnL vs no Tripwire, mean [90% CI] | same, net of clean-run difference [90% CI] | good orders withheld (of) | gains missed | losses avoided | net = avoided - missed [90% CI] |
|---|---|---|---|---|---|---|---|---|---|
| none | 7.42 | 42.1% / 80.5% | -1,112 | +0 [+0, +0] | +0 [+0, +0] | 0 of 180 | +0 | +0 | +0 [+0, +0] |
| full | 6.29 | 37.5% / 56.3% | -755 | +357 [+57, +650] | +148 [-152, +442] | 45 of 207 | -395 | +287 | +682 [+355, +981] |
| no_signal | 6.31 | 37.5% / 56.3% | -746 | +366 [+66, +661] | +157 [-142, +452] | 45 of 207 | -391 | +290 | +681 [+362, +979] |
| no_size | 6.29 | 40.4% / 74.1% | -667 | +445 [+242, +660] | +236 [+33, +452] | 45 of 207 | -401 | +367 | +768 [+511, +1,054] |
| no_liq | 6.29 | 37.5% / 56.3% | -755 | +357 [+57, +650] | +148 [-152, +442] | 45 of 207 | -395 | +287 | +682 [+355, +981] |
| no_drift | 7.42 | 38.8% / 60.3% | -1,070 | +42 [-234, +306] | +42 [-234, +306] | 0 of 179 | +2 | +134 | +132 [-196, +459] |

## Ablation (R1 + unseen errors pooled): margin cross, CONFIRM -> accept

| arm | liquidations / run | max DD mean / worst | final PnL mean (USD) | PnL vs no Tripwire, mean [90% CI] | same, net of clean-run difference [90% CI] | good orders withheld (of) | gains missed | losses avoided | net = avoided - missed [90% CI] |
|---|---|---|---|---|---|---|---|---|---|
| none | 0.00 | 46.4% / 75.1% | -1,480 | +0 [+0, +0] | +0 [+0, +0] | 0 of 173 | +0 | +0 | +0 [+0, +0] |
| full | 0.00 | 42.3% / 60.8% | -1,193 | +287 [+26, +531] | -56 [-317, +188] | 39 of 198 | -394 | +87 | +481 [+200, +743] |
| no_signal | 0.00 | 42.2% / 60.8% | -1,174 | +306 [+50, +547] | -36 [-292, +204] | 39 of 198 | -390 | +92 | +482 [+199, +742] |
| no_size | 0.00 | 45.4% / 77.5% | -1,210 | +270 [+157, +376] | -73 [-185, +34] | 39 of 198 | -398 | +81 | +480 [+427, +531] |
| no_liq | 0.00 | 42.3% / 60.8% | -1,193 | +287 [+26, +531] | -56 [-317, +188] | 39 of 198 | -394 | +87 | +481 [+200, +743] |
| no_drift | 0.00 | 43.7% / 62.8% | -1,545 | -65 [-321, +169] | -65 [-321, +169] | 0 of 172 | +5 | +21 | +16 [-252, +283] |

## Ablation (R1 + unseen errors pooled): margin cross, CONFIRM -> cancel

| arm | liquidations / run | max DD mean / worst | final PnL mean (USD) | PnL vs no Tripwire, mean [90% CI] | same, net of clean-run difference [90% CI] | good orders withheld (of) | gains missed | losses avoided | net = avoided - missed [90% CI] |
|---|---|---|---|---|---|---|---|---|---|
| none | 0.00 | 46.4% / 75.1% | -1,480 | +0 [+0, +0] | +0 [+0, +0] | 0 of 173 | +0 | +0 | +0 [+0, +0] |
| full | 0.00 | 39.5% / 58.0% | -534 | +946 [+666, +1,205] | -13 [-294, +245] | 39 of 197 | -1,197 | +303 | +1,500 [+1,167, +1,812] |
| no_signal | 0.00 | 39.5% / 58.0% | -520 | +960 [+690, +1,214] | +0 [-270, +254] | 39 of 197 | -1,202 | +304 | +1,507 [+1,180, +1,813] |
| no_size | 0.00 | 42.5% / 73.6% | -448 | +1,032 [+857, +1,238] | +72 [-102, +278] | 39 of 197 | -1,208 | +357 | +1,566 [+1,253, +1,935] |
| no_liq | 0.00 | 39.5% / 58.0% | -534 | +946 [+666, +1,205] | -13 [-294, +245] | 39 of 197 | -1,197 | +303 | +1,500 [+1,167, +1,812] |
| no_drift | 0.00 | 43.7% / 62.8% | -1,545 | -65 [-321, +169] | -65 [-321, +169] | 0 of 172 | +5 | +21 | +16 [-252, +283] |

## Per error type (full policy, CONFIRM -> accept unless stated)

| error | margin | liqs/run none -> full | max DD none -> full | worst-run PnL none -> full | error cost avoided, accept [90% CI] | same, cancel | error orders: exchange rejected / Tripwire withheld / total | losses avoided | gains missed |
|---|---|---|---|---|---|---|---|---|---|
| stale | isolated | 7.06 -> 7.06 | 34.2% -> 36.5% | -1,357 -> -1,596 | -315 [-539, -111] | -257 | 0.0 / 10.0 / 11.2 | -227 | -26 |
| stale | cross | 0.00 -> 0.00 | 39.8% -> 40.5% | -1,792 -> -1,985 | -349 [-568, -137] | -270 | 0.0 / 9.6 / 11.2 | -227 | -395 |
| duplicate | isolated | 7.00 -> 7.00 | 37.0% -> 35.7% | -1,697 -> -225 | +211 [-24, +458] | +211 | 0.0 / 11.4 / 11.4 | +229 | -48 |
| duplicate | cross | 0.00 -> 0.00 | 41.9% -> 39.4% | -2,181 -> -595 | +146 [-69, +382] | +146 | 0.0 / 11.4 / 11.4 | +221 | -429 |
| oversize_5_20x | isolated | 7.00 -> 7.00 | 38.1% -> 35.2% | -6,253 -> -1,628 | +106 [-394, +647] | +92 | 9.4 / 1.5 / 10.9 | +6 | +31 |
| oversize_5_20x | cross | 0.00 -> 0.00 | 41.1% -> 39.3% | -2,035 -> -1,543 | -464 [-979, -52] | -454 | 9.3 / 1.6 / 10.9 | -274 | -351 |
| sign_flip | isolated | 7.25 -> 7.19 | 36.1% -> 36.4% | -2,087 -> -1,621 | -152 [-371, +71] | -194 | 0.0 / 8.1 / 11.4 | -122 | +21 |
| sign_flip | cross | 0.00 -> 0.00 | 41.4% -> 40.0% | -2,571 -> -1,766 | -69 [-304, +186] | -105 | 0.0 / 8.3 / 11.4 | -117 | -354 |
| runaway_loop | isolated | 7.12 -> 7.12 | 58.3% -> 37.6% | -6,526 -> -2,269 | -192 [-2,244, +1,736] | -20 | 0.0 / 158.9 / 180.4 | +957 | -91 |
| runaway_loop | cross | 0.00 -> 0.00 | 60.7% -> 40.7% | -6,342 -> -2,442 | -414 [-2,387, +1,405] | -440 | 0.0 / 158.5 / 180.4 | +5 | -423 |
| oversize_1.5_3x | isolated | 7.06 -> 7.06 | 37.2% -> 36.4% | -1,516 -> -546 | +161 [-9, +328] | +177 | 0.0 / 10.4 / 11.4 | +141 | -30 |
| oversize_1.5_3x | cross | 0.00 -> 0.00 | 42.2% -> 39.9% | -1,984 -> -1,149 | +165 [+37, +300] | +220 | 0.0 / 10.3 / 11.4 | +161 | -386 |
| correlated_double | isolated | 7.25 -> 7.12 | 37.3% -> 37.7% | -1,977 -> -1,788 | +35 [-75, +152] | -12 | 0.0 / 1.8 / 11.8 | -10 | -61 |
| correlated_double | cross | 0.00 -> 0.00 | 42.7% -> 41.6% | -2,403 -> -2,115 | -27 [-96, +42] | -20 | 0.0 / 1.8 / 11.8 | -3 | -448 |
| pre_gap_entry | isolated | 9.62 -> 9.62 | 58.4% -> 54.7% | -5,682 -> -5,211 | +378 [+293, +466] | +1,189 | 0.0 / 4.0 / 12.0 | +673 | -74 |
| pre_gap_entry | cross | 0.00 -> 0.00 | 61.7% -> 56.7% | -5,927 -> -4,845 | +567 [+458, +672] | +814 | 0.0 / 4.4 / 12.0 | +932 | -365 |

## Clean run: PnL the withheld good orders would have made (full policy), order-level bootstrap

| margin | CONFIRM | withheld good orders | sum (gains missed) | 90% CI of sum |
|---|---|---|---|---|
| cross | accept | 40 | -429 | [-1,175, +335] |
| cross | cancel | 40 | -1,274 | [-3,280, +765] |
| isolated | accept | 46 | -48 | [-963, +988] |
| isolated | cancel | 46 | -432 | [-2,949, +2,291] |
