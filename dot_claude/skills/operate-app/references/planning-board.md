# Planning board

One short page per app that shows the owner what is waiting for them, what is being worked on
and what came of it. Use it when questions, ideas and results are spread over updates, or when
nobody remembers to read a result. It records decisions; it never grants approval. Keep it
private when the repository is public.

## A card

Plain Markdown is enough: one table row per card with an id that is never reused, a title that
says what it is, a state, why it matters with its number, the next step and a date.

| State | Must have |
| --- | --- |
| Waiting for the owner | A question that "yes" can answer, and the day it was first asked |
| Being worked on | The day it should be done or looked at again |
| Live and measured | What is expected, and the day to read the result |
| On hold | The day or event that ends it |
| Idea | Why it could matter |

Under the table, each waiting card says in plain words what it is, what yes does, what no does
and which one you suggest. Leave out secrets, customer data and how to exploit anything.

## Keeping it true

- Change the card the day something is asked, decided, started or released.
- Each morning, read the results that are due and move finished cards to Done with what came
  of them, also when that was nothing.
- At most two cards per app being worked on, and at most five questions marked to ask first:
  the ones that bring a customer closer or remove a risk.
- Ask again once after 14 days, smaller or in other words. Then drop the question.
- A small script should list missing dates, overdue results and too many cards at once.
- Once a week, compare what was expected with what happened and drop ideas nobody touched.
