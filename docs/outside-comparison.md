# Comparing with enCodePlus search and Google AI

These checks are done by hand. Automated searches would break Google's terms,
and the enCodePlus site asks automated tools not to crawl it. Record results
in [data/eval/outside_comparison.csv](../data/eval/outside_comparison.csv).
It opens in Google Sheets or Excel; download it back as CSV when you're done.

## enCodePlus search

1. Open the [code](https://online.encodeplus.com/regs/hermosabeach-ca/doc-viewer.aspx#secid--1)
   and use its search box.
2. Type the question **exactly as written** in the sheet. People type
   questions, not keywords, and that's the comparison.
3. Note where the first correct section appears in the results (1 = first),
   or leave it blank if it isn't in the first 10.
4. Optional: in `notes`, record whether a keyword version worked, e.g.
   "styrofoam" vs "polystyrene".

## Google AI

1. Search Google for the question with "Hermosa Beach" added in front, e.g.
   "Hermosa Beach can I bring my dog to the beach".
2. If an AI Overview appears, compare it with the expected facts in the
   sheet: **right** (all facts, nothing wrong), **partial** (some missing),
   **wrong** (states something that contradicts the code). Write "no
   overview" if none shows.
3. Note whether it links to a correct section on enCodePlus.
4. Note any other city's rules, outdated numbers, or third-party sources
   presented as the code.

## Tips

- Use a private/incognito window so past searches don't shape results.
- Do all 40 in one or two sittings; Google's answers change over time.
- Write down the date you ran them.
- The three "not in code" questions test whether Google invents an answer
  where ours says "the code doesn't address this".

When it's filled in, save it over the same file and add the results to the
comparison table in [decisions.md](decisions.md).
