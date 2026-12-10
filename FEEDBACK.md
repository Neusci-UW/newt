# Student feedback on lessons and guides

Every lesson (`src/newt/lessons/*.html`) and guide (`src/newt/web/static/guides/*.html`) ends
with an anonymous feedback card from `feedback.js`. There are two identical copies:
`src/newt/lessons/feedback.js` (the lessons submodule, also on the live site) and
`src/newt/web/static/feedback.js`. When you change one, change the other too.

The card asks:

| Field        | Answer                          |
| ------------ | ------------------------------- |
| `clarity`    | 1–5 (1 confusing · 5 very clear) |
| `useful`     | 1–5 (1 not useful · 5 very useful) |
| `difficulty` | Too easy / About right / Too hard |
| `minutes`    | <5 / 5–15 / 15–30 / 30+         |
| `helped`     | What helped most? (free text)    |
| `confused`   | What confused you, or what should change? (free text) |

It also sends `page` (for example `lesson:rc_membrane` or `guide:spikes`) and `app`
(`newt` in the Qt app, `web` in a browser). Nothing that names the student is sent.
A student can skip any question but must answer at least one.

## Set up the Google Form

1. Make a new Google Form. Under **Settings → Responses**, leave **Collect email addresses**
   off and **Limit to 1 response** off. Sign-in must not be required, or the posts fail.
2. Add eight **Short answer** questions, titled `page`, `app`, `clarity`, `useful`,
   `difficulty`, `minutes`, `helped`, `confused`. Use Short answer, not scales or choices:
   Google rejects a value that doesn't match an option exactly, and with short answers the
   numbers still land in the sheet.
3. Click **⋮ → Get pre-filled link**, type something into every question
   (`x1`, `x2`, and so on), then **Get link → Copy link**. The link holds
   `entry.123456789=x1&...`. Each number is that question's entry id.
4. In both copies of `feedback.js`, fill in `FORM`:
   ```js
   const FORM = {
     url: 'https://docs.google.com/forms/d/e/<form id>/formResponse',
     entry: {page: '123456789', app: '...', clarity: '...', useful: '...',
             difficulty: '...', minutes: '...', helped: '...', confused: '...'},
   };
   ```
   The `<form id>` is the long id in the pre-filled link, after `/forms/d/e/`.
5. Under **Responses**, link the form to a Google Sheet. Then make a pivot table on
   `page`, averaging `clarity` and `useful` and counting `difficulty` and `minutes`. Read
   the comments by filtering on `page`.

## How it behaves

- After sending, a page shows "Thanks, your feedback is in" with a **Send more** button.
  This is remembered per page on that computer.
- Responses made offline, or before `FORM.url` is set, wait in the page's localStorage.
  They're posted the next time any lesson or guide opens online.
- Google sends back no readable reply, so the card can't confirm the form accepted a
  post. Check the sheet after the first test send.
- Using the responses for research (beyond improving the course) needs a UW IRB exemption
  first.
