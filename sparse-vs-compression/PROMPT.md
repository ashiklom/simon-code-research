# sparse-vs-compression: prompts

## Prompt

Another idea: How well does an explicit sparse representation of sparse datasets like precipitation do compared to just relying on compression (e.g., Huffman coding) to do the sparseness? I'm thinking of a sparse data model that is roughly just a table of x,y,z positions and their values for all non zero values, with all remaining grid cells assumed to be zero. Start with existing implementations of sparse data structures, then invent your own only if you see opportunities for improvement. Try a few different things.

Based on the existing content, suggest whether this should be added to the compression exploration, the partial reads exploration, or a new experiment.

Then, create a plan for me to review before executing.

## Claude: recommendation and plan

(Claude recommended a new experiment, `sparse-vs-compression`, rather than adding to `compression-exploration` or
`partial-chunk-reads`, and submitted a plan for review in plan mode. The plan as finally approved is in
[PLAN.md](PLAN.md). The first version listed Binsparse as "if a usable Python implementation exists. Otherwise it is
described on the methods page only.")

## Plan review comment

On selected text:

```
> Binsparse (the proposed sparse spec for Zarr/HDF5), if a usable Python implementation exists. Otherwise it is
> described on the methods page only.
```

if you can't find one, add a task at the end -- after the other work -- to try to implement your own MVP.

## Answer

(Claude added phase 8, a Binsparse MVP after all other work, and the plan was approved.)

## Claude: question

Want me to fast-forward `main` to this branch, push `main` to GitHub so Pages publishes it, and then delete the `claude/peaceful-cerf-toifih` branch locally and on GitHub?

## Answer

yes, fast-forward main and push
