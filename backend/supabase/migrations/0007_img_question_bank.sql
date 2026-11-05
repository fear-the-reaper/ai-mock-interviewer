-- AMI-62: the IMG residency question bank (docs/content/img-question-bank.md, 2026-11-05):
-- curated from an owner-provided copy of a crowd-sourced sheet of reported interview questions.
-- The questions are normalised and de-duplicated, and the key points are original. They are added
-- as shared starters like 0006 (owner_id is null: read-only, "Duplicate to edit"), with six
-- "IMG residency: ..." interviews on the "Residency interview" rubric. Nothing changes in the
-- schema, the policies or any existing row; interview 4 of 0006 stays as it is.
--
--   questions   every kept question, each with residency, img and one or two theme tags, and
--               3 private key points
--   interviews  6, of 6 questions each, in the document's order
--
-- The content is the one jsonb document below, exactly as the document has it. Nothing uses a
-- generated id: the rubric is found by its title, interviews by title and questions by their
-- text, all among the starters.
--
-- Idempotent: a row is inserted only when no starter with that title or text exists, and the
-- items use `on conflict do nothing`, so a second run inserts nothing. A final check raises,
-- and the whole block rolls back, unless every interview has exactly its questions in order and
-- every bank question exists as a starter.
--
-- created_at: one second apart, just before the oldest existing starter, so newest-first lists
-- keep "General interview" and the 0006 starters first, in their order, then these in the
-- document's order.
--
-- Needs 0006 (the "Residency interview" rubric). Apply: the Manager, through the Supabase
-- connector, after review. Checked locally by backend/scripts/check_migrations.sh (applied twice).

do $migration$
declare
  doc constant jsonb := $imgbank${
  "rubric_title": "Residency interview",
  "questions": [
    {
      "question": "Why did you choose this specialty?",
      "tags": [
        "residency",
        "img",
        "motivation"
      ],
      "key_points": [
        "Specific clinical experiences that drew them to the specialty, told concretely",
        "What they enjoy in its day-to-day work, beyond its reputation",
        "A realistic picture that includes the hard parts of the field"
      ]
    },
    {
      "question": "What have you done to make sure this specialty is right for you?",
      "tags": [
        "residency",
        "img",
        "motivation"
      ],
      "key_points": [
        "Rotations, electives or projects in the field beyond the minimum",
        "Conversations with residents and mentors about the real work",
        "What they learned that tested the choice and why it held"
      ]
    },
    {
      "question": "How did lifestyle considerations factor into your choice of specialty?",
      "tags": [
        "residency",
        "img",
        "motivation"
      ],
      "key_points": [
        "Honest that lifestyle is one factor, without making it the main reason",
        "The clinical and personal reasons for the specialty come first",
        "Realistic about the demands of training in the field"
      ]
    },
    {
      "question": "What do you see as the best and the hardest parts of this specialty?",
      "tags": [
        "residency",
        "img",
        "motivation"
      ],
      "key_points": [
        "Positives tied to things they have actually seen or done",
        "Names real downsides, not trivial ones",
        "How they plan to stay engaged and well despite the hard parts"
      ]
    },
    {
      "question": "What will be the toughest part of this specialty for you personally?",
      "tags": [
        "residency",
        "img",
        "motivation",
        "strengths-weaknesses"
      ],
      "key_points": [
        "A real, specific challenge rather than a disguised strength",
        "Shows they understand why it will be hard for them",
        "What they are already doing to prepare for it"
      ]
    },
    {
      "question": "Why would you be good in this specialty?",
      "tags": [
        "residency",
        "img",
        "motivation"
      ],
      "key_points": [
        "Two or three traits that match what the specialty demands",
        "Evidence for each from rotations or work",
        "Confident without overclaiming; open about what they still need to learn"
      ]
    },
    {
      "question": "What makes an ideal doctor in this specialty?",
      "tags": [
        "residency",
        "img",
        "motivation"
      ],
      "key_points": [
        "Qualities specific to the specialty's work, not generic virtues",
        "An example of a doctor who showed them",
        "How they are building those qualities themselves"
      ]
    },
    {
      "question": "What challenges will this specialty face in the next ten years?",
      "tags": [
        "residency",
        "img",
        "motivation",
        "health-policy"
      ],
      "key_points": [
        "One or two real trends, such as workforce, technology, an ageing population or access",
        "How those trends affect patients and doctors",
        "How they would like to contribute to meeting them"
      ]
    },
    {
      "question": "What motivates you?",
      "tags": [
        "residency",
        "img",
        "motivation",
        "personal"
      ],
      "key_points": [
        "A specific motivator, illustrated with an example",
        "Connects to patient care, learning or service",
        "Shows it can carry them through hard days in residency"
      ]
    },
    {
      "question": "What are you passionate about?",
      "tags": [
        "residency",
        "img",
        "motivation",
        "personal"
      ],
      "key_points": [
        "One genuine passion described in detail",
        "What they actually do about it",
        "What it says about how they work with patients or colleagues"
      ]
    },
    {
      "question": "If you hadn't chosen medicine, what would you be doing?",
      "tags": [
        "residency",
        "img",
        "motivation",
        "curveball"
      ],
      "key_points": [
        "A genuine alternative with a reason, kept brief",
        "Links the underlying interest back to why they chose medicine",
        "Does not sound like doubt about being a doctor"
      ]
    },
    {
      "question": "What are you looking for in a residency program?",
      "tags": [
        "residency",
        "img",
        "program-fit"
      ],
      "key_points": [
        "Two or three concrete priorities, such as teaching, patient mix, culture and support",
        "Why each priority matters for their growth as a doctor",
        "Shows they researched what this kind of program offers"
      ]
    },
    {
      "question": "What do you look for in a program director or an attending?",
      "tags": [
        "residency",
        "img",
        "program-fit",
        "teaching"
      ],
      "key_points": [
        "Qualities of a good teacher and leader: approachable, clear expectations, regular feedback",
        "An example of a supervisor who did this well",
        "What they give back in return: preparation, reliability, openness to feedback"
      ]
    },
    {
      "question": "What do you know about this city, and what are you looking forward to about living here?",
      "tags": [
        "residency",
        "img",
        "program-fit"
      ],
      "key_points": [
        "Specific knowledge of the area and its patient population",
        "Personal reasons the location suits them",
        "Realistic about the move and how they will settle in"
      ]
    },
    {
      "question": "Do you have any ties to this area?",
      "tags": [
        "residency",
        "img",
        "program-fit"
      ],
      "key_points": [
        "An honest answer, whether or not they have ties",
        "Reasons they would thrive and want to stay here",
        "How they will build support and community after moving"
      ]
    },
    {
      "question": "How did you learn about this program?",
      "tags": [
        "residency",
        "img",
        "program-fit"
      ],
      "key_points": [
        "The real route: a resident, a mentor, a rotation or their own research",
        "What first caught their interest",
        "What they have learned since that strengthened it"
      ]
    },
    {
      "question": "What do you think of our mission, and how does your experience fit it?",
      "tags": [
        "residency",
        "img",
        "program-fit"
      ],
      "key_points": [
        "Knows the substance of the mission, not just its slogan",
        "A meaningful experience of theirs that matches it",
        "What they would add to it as a resident"
      ]
    },
    {
      "question": "What do you see as the strengths of this program, and what would you change?",
      "tags": [
        "residency",
        "img",
        "program-fit"
      ],
      "key_points": [
        "Specific strengths from their research or the interview day",
        "A fair, tactful area to grow, framed constructively",
        "How they would help with it rather than only point it out"
      ]
    },
    {
      "question": "How would you shape the curriculum here?",
      "tags": [
        "residency",
        "img",
        "program-fit",
        "teaching"
      ],
      "key_points": [
        "One or two concrete ideas grounded in their own training",
        "Respect for what already works",
        "Willingness to help make the change happen"
      ]
    },
    {
      "question": "What kind of colleagues are you looking for?",
      "tags": [
        "residency",
        "img",
        "program-fit",
        "teamwork"
      ],
      "key_points": [
        "Qualities they value in co-residents, with reasons",
        "How they themselves contribute to a good group",
        "An example of a colleague who made a difference"
      ]
    },
    {
      "question": "Why do you want to train at a community or for-profit hospital?",
      "tags": [
        "residency",
        "img",
        "program-fit"
      ],
      "key_points": [
        "What this setting offers: hands-on experience, patient mix, close supervision",
        "Aware of the trade-offs compared with an academic center",
        "How it fits their goals after residency"
      ]
    },
    {
      "question": "What questions do you have for us?",
      "tags": [
        "residency",
        "img",
        "program-fit"
      ],
      "key_points": [
        "Specific questions that show they researched the program",
        "About training, the residents' experience and support",
        "Avoids questions answered on the website or already covered"
      ]
    },
    {
      "question": "We have a minute left. What would you like us to remember about you?",
      "tags": [
        "residency",
        "img",
        "program-fit",
        "personal"
      ],
      "key_points": [
        "One or two key points they have not covered fully",
        "Why they fit the program",
        "A confident, brief close"
      ]
    },
    {
      "question": "Are you interested in academic medicine or clinical practice?",
      "tags": [
        "residency",
        "img",
        "career-goals"
      ],
      "key_points": [
        "A current leaning with honest reasons",
        "Open to exploring both during residency",
        "How the program's opportunities support either path"
      ]
    },
    {
      "question": "What skills do you most want to develop during residency?",
      "tags": [
        "residency",
        "img",
        "career-goals"
      ],
      "key_points": [
        "Two or three specific skills, not a generic list",
        "Why those skills matter for their goals",
        "How they will practise them and ask for feedback"
      ]
    },
    {
      "question": "What kind of legacy do you want to leave?",
      "tags": [
        "residency",
        "img",
        "career-goals",
        "personal"
      ],
      "key_points": [
        "Values rather than titles or awards",
        "Tied to patients, community or teaching",
        "Concrete about how they will live it day to day"
      ]
    },
    {
      "question": "Looking back at the end of your career, what do you think you might regret?",
      "tags": [
        "residency",
        "img",
        "career-goals",
        "personal"
      ],
      "key_points": [
        "An honest reflection, such as missed time or not speaking up",
        "What they are doing now to avoid it",
        "Balanced and thoughtful rather than gloomy"
      ]
    },
    {
      "question": "How do you see your role as a physician fitting with your role in the community?",
      "tags": [
        "residency",
        "img",
        "career-goals"
      ],
      "key_points": [
        "Specific ways they engage: education, volunteering, local health issues",
        "An example from their past",
        "A commitment they can sustain during residency"
      ]
    },
    {
      "question": "What will you do differently when you become an attending?",
      "tags": [
        "residency",
        "img",
        "career-goals",
        "leadership"
      ],
      "key_points": [
        "Specific habits learned from good and poor examples",
        "How they want to teach and treat their team",
        "Grounded in what they experienced as a trainee"
      ]
    },
    {
      "question": "Walk me through your journey up to this point.",
      "tags": [
        "residency",
        "img",
        "path-and-gaps"
      ],
      "key_points": [
        "A clear timeline of the key steps: school, training, work and US experience",
        "The reasons behind each choice",
        "Ends with why they are ready for residency now"
      ]
    },
    {
      "question": "What was a defining moment or turning point in your medical journey?",
      "tags": [
        "residency",
        "img",
        "path-and-gaps",
        "behavioural"
      ],
      "key_points": [
        "One specific moment, told concretely",
        "What changed in them because of it",
        "How it still shows in the way they practise"
      ]
    },
    {
      "question": "Tell me about your medical education and why you chose your school.",
      "tags": [
        "residency",
        "img",
        "path-and-gaps"
      ],
      "key_points": [
        "The school and its style of training, including clinical exposure",
        "What they gained from it",
        "Honest about gaps and how they have filled them since"
      ]
    },
    {
      "question": "What have you learned about yourself from your previous jobs?",
      "tags": [
        "residency",
        "img",
        "path-and-gaps"
      ],
      "key_points": [
        "The role and the responsibilities they held",
        "One lesson about themselves, with an example",
        "How it transfers to residency"
      ]
    },
    {
      "question": "How have your past experiences prepared you for the demands of residency?",
      "tags": [
        "residency",
        "img",
        "path-and-gaps"
      ],
      "key_points": [
        "Specific experiences matched to residency demands: workload, responsibility, systems",
        "Evidence of handling pressure and long hours",
        "Honest about what they still need to learn"
      ]
    },
    {
      "question": "How prepared are you to care for the patients and conditions we see here?",
      "tags": [
        "residency",
        "img",
        "path-and-gaps",
        "us-experience"
      ],
      "key_points": [
        "Knows the local patient population and its common conditions",
        "Relevant clinical experience, ideally in a similar setting",
        "A plan to close any gaps quickly"
      ]
    },
    {
      "question": "Have you taken Step 3, and if not, what is your plan?",
      "tags": [
        "residency",
        "img",
        "path-and-gaps",
        "visa"
      ],
      "key_points": [
        "Current status and dates, stated plainly",
        "Why that timing, including visa or licensing needs if relevant",
        "Confident it will not delay starting residency"
      ]
    },
    {
      "question": "Do your test scores reflect your abilities?",
      "tags": [
        "residency",
        "img",
        "path-and-gaps",
        "strengths-weaknesses"
      ],
      "key_points": [
        "Honest about what the scores show and what they don't",
        "Other evidence of ability: clinical evaluations, progress, letters",
        "No excuses and no blaming"
      ]
    },
    {
      "question": "Did you have any academic challenges during medical school?",
      "tags": [
        "residency",
        "img",
        "path-and-gaps"
      ],
      "key_points": [
        "An honest answer, with the context",
        "What they did about it: study changes, asking for help",
        "The outcome and what they still do differently"
      ]
    },
    {
      "question": "What was the hardest part of medical school for you?",
      "tags": [
        "residency",
        "img",
        "path-and-gaps"
      ],
      "key_points": [
        "A real difficulty, such as a subject, a rotation or a period of life",
        "How they handled it",
        "What it taught them about themselves"
      ]
    },
    {
      "question": "If you failed an important exam, what would you do?",
      "tags": [
        "residency",
        "img",
        "path-and-gaps",
        "stress"
      ],
      "key_points": [
        "Owns it calmly, without panic or blame",
        "Analyses why and makes a concrete plan with help and a schedule",
        "Keeps patient care and other duties on track meanwhile"
      ]
    },
    {
      "question": "What will you do if you don't match this year?",
      "tags": [
        "residency",
        "img",
        "path-and-gaps"
      ],
      "key_points": [
        "A calm, realistic plan B: clinical work, research or strengthening the application",
        "Still committed, or a thoughtful alternative",
        "No bitterness; shows resilience"
      ]
    },
    {
      "question": "How do you rank in your class?",
      "tags": [
        "residency",
        "img",
        "path-and-gaps"
      ],
      "key_points": [
        "An honest answer, or how their school assesses students if it doesn't rank",
        "Context for the number",
        "Other evidence of how they perform"
      ]
    },
    {
      "question": "What rotation are you on now, and what are you learning from it?",
      "tags": [
        "residency",
        "img",
        "path-and-gaps",
        "us-experience"
      ],
      "key_points": [
        "Where they are and what their role is",
        "One specific thing they have learned there",
        "How it prepares them for residency"
      ]
    },
    {
      "question": "Tell me about your typical workday.",
      "tags": [
        "residency",
        "img",
        "path-and-gaps"
      ],
      "key_points": [
        "A concrete description of their current routine",
        "Their responsibilities and how they prioritise",
        "How it prepares them for residency hours"
      ]
    },
    {
      "question": "What clinical experience do you have in this specialty?",
      "tags": [
        "residency",
        "img",
        "path-and-gaps",
        "us-experience"
      ],
      "key_points": [
        "Where, how long, and their actual role",
        "One patient or skill that shows the level they worked at",
        "What they still want to build"
      ]
    },
    {
      "question": "Tell me about your experience with procedures.",
      "tags": [
        "residency",
        "img",
        "path-and-gaps",
        "us-experience"
      ],
      "key_points": [
        "An honest list with the level of supervision for each",
        "One procedure walked through step by step, with consent and safety",
        "Knows their limits and when to call for help"
      ]
    },
    {
      "question": "What experience do you have with electronic health records?",
      "tags": [
        "residency",
        "img",
        "path-and-gaps",
        "us-experience"
      ],
      "key_points": [
        "The systems they have used and for what: notes, orders, results",
        "How quickly they learn new systems, with an example",
        "Safe habits: accurate documentation and closing the loop on results"
      ]
    },
    {
      "question": "What languages do you speak, and how have you used them with patients?",
      "tags": [
        "residency",
        "img",
        "path-and-gaps",
        "communication"
      ],
      "key_points": [
        "Languages and level, stated honestly",
        "An example of helping a patient in their language",
        "Knows when a professional interpreter is still needed"
      ]
    },
    {
      "question": "What gaps were there in your medical training, and how have you addressed them?",
      "tags": [
        "residency",
        "img",
        "path-and-gaps",
        "strengths-weaknesses"
      ],
      "key_points": [
        "Specific gaps, named without disparaging their school",
        "What they did to fill them: rotations, courses, practice",
        "Evidence that the gaps are closing"
      ]
    },
    {
      "question": "How have you grown since you started medical school?",
      "tags": [
        "residency",
        "img",
        "behavioural",
        "personal"
      ],
      "key_points": [
        "Specific changes in skills, attitudes or confidence",
        "The experiences that caused them",
        "Where they still want to grow"
      ]
    },
    {
      "question": "Tell me about a hardship you have faced outside medicine.",
      "tags": [
        "residency",
        "img",
        "behavioural",
        "personal"
      ],
      "key_points": [
        "A real hardship, shared at a level of detail they are comfortable with",
        "What they did about it",
        "How it shaped their resilience or empathy"
      ]
    },
    {
      "question": "Tell me about a time you showed resilience.",
      "tags": [
        "residency",
        "img",
        "behavioural",
        "stress"
      ],
      "key_points": [
        "A setback with real stakes",
        "How they kept going: support, routine, perspective",
        "What they would tell someone facing the same thing"
      ]
    },
    {
      "question": "Tell me about a time you failed.",
      "tags": [
        "residency",
        "img",
        "behavioural"
      ],
      "key_points": [
        "A real failure, not a success in disguise",
        "Their own part in it, owned without excuses",
        "What they changed afterwards"
      ]
    },
    {
      "question": "Tell me about a difficult decision you made in the last year.",
      "tags": [
        "residency",
        "img",
        "behavioural"
      ],
      "key_points": [
        "The real options and their trade-offs",
        "How they decided: information, advice, values",
        "The outcome and what they learned"
      ]
    },
    {
      "question": "Tell me about a time something didn't go according to plan.",
      "tags": [
        "residency",
        "img",
        "behavioural"
      ],
      "key_points": [
        "The plan and what went wrong",
        "How they adapted in the moment",
        "What they now do differently when planning"
      ]
    },
    {
      "question": "Tell me about a time you had to think outside the box to solve a problem.",
      "tags": [
        "residency",
        "img",
        "behavioural"
      ],
      "key_points": [
        "The problem and why the usual approach didn't work",
        "The idea and how they tested it with others",
        "The outcome and how the team received it"
      ]
    },
    {
      "question": "Tell me about a time you made a personal sacrifice for a patient.",
      "tags": [
        "residency",
        "img",
        "behavioural",
        "patient-story"
      ],
      "key_points": [
        "A specific situation and what they gave up",
        "Why the patient's need justified it",
        "Keeps professional boundaries and their own wellbeing in view"
      ]
    },
    {
      "question": "What is the greatest sacrifice you have made to get where you are?",
      "tags": [
        "residency",
        "img",
        "behavioural",
        "personal"
      ],
      "key_points": [
        "An honest sacrifice, described simply",
        "Why it was worth it to them",
        "How they keep balance now"
      ]
    },
    {
      "question": "Tell me about a time you went above and beyond for a patient.",
      "tags": [
        "residency",
        "img",
        "behavioural",
        "patient-story"
      ],
      "key_points": [
        "A concrete action beyond what was expected",
        "Within their role and professional boundaries",
        "The difference it made for the patient"
      ]
    },
    {
      "question": "Tell me about a time you did the right thing when it was hard.",
      "tags": [
        "residency",
        "img",
        "behavioural",
        "ethics"
      ],
      "key_points": [
        "The pressure against doing it",
        "What they did, and how they did it respectfully",
        "The outcome, and whether they would do the same again"
      ]
    },
    {
      "question": "Tell me about a time you misjudged someone and changed your mind.",
      "tags": [
        "residency",
        "img",
        "behavioural"
      ],
      "key_points": [
        "Honest about the first judgement",
        "What changed their view",
        "The lasting lesson about assumptions"
      ]
    },
    {
      "question": "Tell me about a time you had to overcome your own bias.",
      "tags": [
        "residency",
        "img",
        "behavioural",
        "ethics"
      ],
      "key_points": [
        "Names the bias honestly",
        "How they noticed it and what they did",
        "How it changed the way they treat patients or colleagues"
      ]
    },
    {
      "question": "Tell me about a time you saw bias affect patient care.",
      "tags": [
        "residency",
        "img",
        "behavioural",
        "ethics"
      ],
      "key_points": [
        "The situation, described without naming people",
        "What they did, or would now do: speak up safely or escalate",
        "What the team or system could learn from it"
      ]
    },
    {
      "question": "What is the achievement you are most proud of?",
      "tags": [
        "residency",
        "img",
        "behavioural",
        "personal"
      ],
      "key_points": [
        "A specific achievement and their own role in it",
        "Why it matters to them",
        "What it shows about how they will work as a resident"
      ]
    },
    {
      "question": "Tell me about a time you worked effectively under pressure.",
      "tags": [
        "residency",
        "img",
        "behavioural",
        "stress"
      ],
      "key_points": [
        "The pressure and the stakes",
        "How they prioritised and stayed calm",
        "The result and what they would repeat"
      ]
    },
    {
      "question": "What do you do when your schedule is suddenly interrupted?",
      "tags": [
        "residency",
        "img",
        "behavioural",
        "stress"
      ],
      "key_points": [
        "Stays calm and re-prioritises by urgency",
        "Tells the people affected and asks for help when needed",
        "An example of doing this on a busy day"
      ]
    },
    {
      "question": "Have you always done the best work you are capable of?",
      "tags": [
        "residency",
        "img",
        "behavioural",
        "strengths-weaknesses"
      ],
      "key_points": [
        "An honest no, with an example",
        "What got in the way",
        "How they guard against it now"
      ]
    },
    {
      "question": "Tell me about a time you had to work with someone you didn't get along with.",
      "tags": [
        "residency",
        "img",
        "conflict",
        "teamwork"
      ],
      "key_points": [
        "Describes the other person fairly",
        "What they did to make the working relationship work",
        "The outcome for the work and the patients"
      ]
    },
    {
      "question": "How would you deal with a co-resident who isn't doing their share of the work?",
      "tags": [
        "residency",
        "img",
        "conflict",
        "teamwork"
      ],
      "key_points": [
        "Talks to them privately first, curious rather than accusing",
        "Keeps patient safety and the team's workload central",
        "Escalates to the chief resident or program director if it continues"
      ]
    },
    {
      "question": "Tell me about a time you were upset by a colleague's or a faculty member's behaviour.",
      "tags": [
        "residency",
        "img",
        "conflict"
      ],
      "key_points": [
        "What happened, described fairly",
        "How they raised it, at the right time and with the right person",
        "What they learned about handling it professionally"
      ]
    },
    {
      "question": "Tell me about a time you handled conflict as a leader.",
      "tags": [
        "residency",
        "img",
        "conflict",
        "leadership"
      ],
      "key_points": [
        "The conflict and their role in the group",
        "How they brought people together: listening, a fair process, a decision",
        "The result and the relationships afterwards"
      ]
    },
    {
      "question": "Tell me about a time a medical team wasn't working well together.",
      "tags": [
        "residency",
        "img",
        "conflict",
        "teamwork"
      ],
      "key_points": [
        "What was going wrong and its effect on patients",
        "What they did from their position on the team",
        "What they learned about good team culture"
      ]
    },
    {
      "question": "Tell me about a time you had a difference of opinion and persuaded the other person.",
      "tags": [
        "residency",
        "img",
        "conflict",
        "communication"
      ],
      "key_points": [
        "The issue and the other person's view",
        "How they persuaded: evidence, listening, timing",
        "Stayed open to being wrong"
      ]
    },
    {
      "question": "Your senior resident insists on a treatment plan you think could harm the patient. What do you do?",
      "tags": [
        "residency",
        "img",
        "conflict",
        "ethics"
      ],
      "key_points": [
        "Raises the concern directly and promptly, with reasons",
        "Escalates to the attending if it isn't resolved: patient safety first",
        "Stays respectful and keeps the disagreement away from the bedside"
      ]
    },
    {
      "question": "A nurse believes your patient needs something you don't think is indicated. How do you handle it?",
      "tags": [
        "residency",
        "img",
        "conflict",
        "teamwork"
      ],
      "key_points": [
        "Takes the concern seriously and goes back to assess the patient",
        "Explains their reasoning and asks what the nurse is seeing",
        "Involves the senior if they still disagree and closes the loop"
      ]
    },
    {
      "question": "Have you had difficulty getting along with supervisors or coworkers?",
      "tags": [
        "residency",
        "img",
        "conflict"
      ],
      "key_points": [
        "An honest answer with a brief example",
        "Their own part in it",
        "What they changed afterwards"
      ]
    },
    {
      "question": "Tell me about a challenging conversation you witnessed with a patient or between colleagues.",
      "tags": [
        "residency",
        "img",
        "conflict",
        "communication"
      ],
      "key_points": [
        "What happened, described without blame",
        "What they learned about handling such conversations",
        "What they would do in that person's place"
      ]
    },
    {
      "question": "What types of people do you find difficult to work with?",
      "tags": [
        "residency",
        "img",
        "conflict",
        "teamwork"
      ],
      "key_points": [
        "An honest answer without being judgemental",
        "How they adapt to work well with them",
        "An example"
      ]
    },
    {
      "question": "Was there a time on rotations when you didn't feel part of the team? How did you handle it?",
      "tags": [
        "residency",
        "img",
        "conflict",
        "teamwork"
      ],
      "key_points": [
        "Honest about the situation",
        "What they did: took initiative, asked for tasks, built relationships",
        "What it taught them about welcoming others"
      ]
    },
    {
      "question": "What feedback have you heard most often?",
      "tags": [
        "residency",
        "img",
        "feedback"
      ],
      "key_points": [
        "An honest pattern, including a critical point",
        "What they did with it",
        "Evidence that it changed their work"
      ]
    },
    {
      "question": "Tell me about feedback that surprised you.",
      "tags": [
        "residency",
        "img",
        "feedback"
      ],
      "key_points": [
        "The feedback and why it surprised them",
        "How they checked it and responded",
        "What they changed"
      ]
    },
    {
      "question": "Tell me about an evaluation you disagreed with.",
      "tags": [
        "residency",
        "img",
        "feedback"
      ],
      "key_points": [
        "What they disagreed with, stated calmly",
        "How they asked for clarification, professionally",
        "What they took from it anyway"
      ]
    },
    {
      "question": "What might your last resident or attending want to change about your work habits?",
      "tags": [
        "residency",
        "img",
        "feedback",
        "strengths-weaknesses"
      ],
      "key_points": [
        "A specific, honest habit",
        "What they are already doing about it",
        "Evidence of progress"
      ]
    },
    {
      "question": "What challenges do you expect in balancing your professional and personal life?",
      "tags": [
        "residency",
        "img",
        "stress"
      ],
      "key_points": [
        "Realistic about the demands of residency",
        "Specific strategies and the support they will rely on",
        "What they will protect, such as health, family time or a hobby"
      ]
    },
    {
      "question": "When are you least efficient or effective?",
      "tags": [
        "residency",
        "img",
        "stress",
        "strengths-weaknesses"
      ],
      "key_points": [
        "An honest situation or habit, such as procrastinating",
        "How they recognise it early",
        "The strategies that work for them"
      ]
    },
    {
      "question": "If a patient had a bad outcome, how would it affect you, and how would you cope?",
      "tags": [
        "residency",
        "img",
        "stress",
        "patient-story"
      ],
      "key_points": [
        "Cares deeply but stays able to function and care for other patients",
        "Reflects, debriefs and learns from it",
        "Uses support: peers, supervisors and wellness resources"
      ]
    },
    {
      "question": "How will you deal with the possibility of being sued?",
      "tags": [
        "residency",
        "img",
        "stress",
        "ethics"
      ],
      "key_points": [
        "Accepts it as a risk of practice without fear driving decisions",
        "Prevention through communication, documentation and honest disclosure",
        "Uses institutional support and keeps caring for patients well"
      ]
    },
    {
      "question": "What are your greatest strengths?",
      "tags": [
        "residency",
        "img",
        "strengths-weaknesses"
      ],
      "key_points": [
        "Two or three strengths, each with evidence",
        "Tied to what residency needs",
        "Confident without arrogance"
      ]
    },
    {
      "question": "What do you think will be your biggest challenge in residency?",
      "tags": [
        "residency",
        "img",
        "strengths-weaknesses"
      ],
      "key_points": [
        "A real, specific challenge, such as new systems, the pace or documentation",
        "What they are doing now to prepare",
        "How they will ask for help"
      ]
    },
    {
      "question": "If you could change one thing about your personality, what would it be?",
      "tags": [
        "residency",
        "img",
        "strengths-weaknesses",
        "personal"
      ],
      "key_points": [
        "An honest trait",
        "Its effect on their work",
        "What they are doing about it"
      ]
    },
    {
      "question": "What part of your CV do you most need to improve?",
      "tags": [
        "residency",
        "img",
        "strengths-weaknesses",
        "research-cv"
      ],
      "key_points": [
        "An honest gap in the CV",
        "A concrete plan to strengthen it",
        "Progress so far"
      ]
    },
    {
      "question": "What misconceptions do people have about you?",
      "tags": [
        "residency",
        "img",
        "strengths-weaknesses",
        "personal"
      ],
      "key_points": [
        "A real misconception and why it arises",
        "What they are really like, with an example",
        "What they do about first impressions"
      ]
    },
    {
      "question": "What will make you a good resident?",
      "tags": [
        "residency",
        "img",
        "strengths-weaknesses"
      ],
      "key_points": [
        "Concrete qualities, such as reliability, teachability and teamwork, with evidence",
        "Understands what residents actually do day to day",
        "Humble about what they still have to learn"
      ]
    },
    {
      "question": "What are your red flags?",
      "tags": [
        "residency",
        "img",
        "strengths-weaknesses",
        "path-and-gaps"
      ],
      "key_points": [
        "Names them directly, or says there are none and why",
        "Context without excuses",
        "Evidence that each one is behind them"
      ]
    },
    {
      "question": "How would your friends and colleagues describe you?",
      "tags": [
        "residency",
        "img",
        "strengths-weaknesses",
        "personal"
      ],
      "key_points": [
        "A few traits with an example for each",
        "Includes one less flattering, honest trait",
        "Consistent with how they come across in the interview"
      ]
    },
    {
      "question": "Describe yourself in three words.",
      "tags": [
        "residency",
        "img",
        "strengths-weaknesses",
        "personal"
      ],
      "key_points": [
        "Three specific words rather than clichés",
        "A brief example for each",
        "Words that fit a good resident"
      ]
    },
    {
      "question": "How would you describe your personality?",
      "tags": [
        "residency",
        "img",
        "strengths-weaknesses",
        "personal"
      ],
      "key_points": [
        "A few traits with examples",
        "How the personality shows in patient care and in teams",
        "Self-aware about its downsides"
      ]
    },
    {
      "question": "How would you describe your decision-making style?",
      "tags": [
        "residency",
        "img",
        "strengths-weaknesses"
      ],
      "key_points": [
        "Their approach: gather information, consult, decide and review",
        "An example under time pressure",
        "Knows when to escalate"
      ]
    },
    {
      "question": "Describe your emotional approach to patients.",
      "tags": [
        "residency",
        "img",
        "strengths-weaknesses",
        "patient-story"
      ],
      "key_points": [
        "Empathy with professional boundaries",
        "An example with a patient",
        "How they sustain it without burning out"
      ]
    },
    {
      "question": "Would you describe yourself as a lifelong learner?",
      "tags": [
        "residency",
        "img",
        "strengths-weaknesses",
        "teaching"
      ],
      "key_points": [
        "Habits they actually keep: reading, questions, courses",
        "Something new they learned recently",
        "How learning improves their patient care"
      ]
    },
    {
      "question": "Tell me about your most challenging patient.",
      "tags": [
        "residency",
        "img",
        "patient-story"
      ],
      "key_points": [
        "A specific, anonymised case",
        "What made it hard and what they did",
        "What they learned and how they would act now"
      ]
    },
    {
      "question": "How do you deal with an upset or angry patient?",
      "tags": [
        "residency",
        "img",
        "patient-story",
        "communication"
      ],
      "key_points": [
        "Stays calm and listens without becoming defensive",
        "Acknowledges the feeling, finds the cause and acts on what they can",
        "Involves the team and follows up"
      ]
    },
    {
      "question": "Tell me about a patient encounter where you had to show empathy.",
      "tags": [
        "residency",
        "img",
        "patient-story",
        "communication"
      ],
      "key_points": [
        "The patient and the situation, anonymised",
        "What they said and did to show empathy",
        "What effect it had on the patient and on them"
      ]
    },
    {
      "question": "Tell me about an emotionally difficult patient encounter.",
      "tags": [
        "residency",
        "img",
        "patient-story",
        "stress"
      ],
      "key_points": [
        "The encounter, described with care",
        "How they handled their own feelings in the moment",
        "What helped afterwards and what they learned"
      ]
    },
    {
      "question": "Tell me about an interesting case and what you learned from it.",
      "tags": [
        "residency",
        "img",
        "patient-story"
      ],
      "key_points": [
        "A brief case summary without identifying details",
        "Why it was interesting, clinically or humanly",
        "The learning and how it changed their practice"
      ]
    },
    {
      "question": "Tell me about a clinical situation that didn't go as well as you would have liked.",
      "tags": [
        "residency",
        "img",
        "patient-story"
      ],
      "key_points": [
        "What happened and their part in it",
        "What they would do differently",
        "The personal or system change that followed"
      ]
    },
    {
      "question": "Describe a clinical situation you handled well.",
      "tags": [
        "residency",
        "img",
        "patient-story"
      ],
      "key_points": [
        "The situation and its stakes",
        "What they did and why it worked",
        "Credits the team where it helped"
      ]
    },
    {
      "question": "Describe a particularly meaningful experience during your medical training.",
      "tags": [
        "residency",
        "img",
        "patient-story"
      ],
      "key_points": [
        "One experience, told specifically",
        "Why it meant so much to them",
        "How it shaped the doctor they want to be"
      ]
    },
    {
      "question": "Tell me about a time in medicine when you didn't like what you saw.",
      "tags": [
        "residency",
        "img",
        "patient-story",
        "ethics"
      ],
      "key_points": [
        "The situation, without blaming individuals",
        "What they did or what they learned",
        "How it shapes their own standards"
      ]
    },
    {
      "question": "Tell me about a time a patient had cultural or other barriers to shared decision-making.",
      "tags": [
        "residency",
        "img",
        "patient-story",
        "communication"
      ],
      "key_points": [
        "The barrier, described respectfully",
        "What they did: interpreter, family, time, asking rather than assuming",
        "How the decision was made and what they learned"
      ]
    },
    {
      "question": "Tell me about a time you helped a patient through a difficult social situation.",
      "tags": [
        "residency",
        "img",
        "patient-story",
        "health-policy"
      ],
      "key_points": [
        "The social barrier and how it affected care",
        "Practical steps: social work, resources, follow-up",
        "The outcome and what they learned about the system"
      ]
    },
    {
      "question": "What kinds of patients do you find hardest to relate to, and how do you build rapport with them?",
      "tags": [
        "residency",
        "img",
        "patient-story",
        "communication"
      ],
      "key_points": [
        "An honest answer without judging the patients",
        "Specific tactics: curiosity, shared goals, consistency",
        "An example where it worked"
      ]
    },
    {
      "question": "Tell me about a time your medical team showed you compassion.",
      "tags": [
        "residency",
        "img",
        "patient-story",
        "teamwork"
      ],
      "key_points": [
        "The moment and what the team did",
        "What it taught them about team culture",
        "How they pass it on"
      ]
    },
    {
      "question": "How do you approach complex patients?",
      "tags": [
        "residency",
        "img",
        "patient-story"
      ],
      "key_points": [
        "A systematic approach: prioritise the problems, review medications, agree goals",
        "Works with the team and other services",
        "Keeps the patient and family informed"
      ]
    },
    {
      "question": "What are your favourite and least favourite chief complaints?",
      "tags": [
        "residency",
        "img",
        "patient-story",
        "curveball"
      ],
      "key_points": [
        "A genuine favourite with the clinical reasoning that makes it interesting",
        "A least favourite approached as something to get better at",
        "Keeps the patient at the centre"
      ]
    },
    {
      "question": "What were your favourite and least favourite rotations?",
      "tags": [
        "residency",
        "img",
        "patient-story",
        "path-and-gaps"
      ],
      "key_points": [
        "Specific reasons for each",
        "The least favourite described without disparaging anyone",
        "What they learned even there"
      ]
    },
    {
      "question": "Tell me about the best teacher or attending you have had.",
      "tags": [
        "residency",
        "img",
        "patient-story",
        "teaching"
      ],
      "key_points": [
        "What that person did that made them great",
        "A moment that shows it",
        "How they copy it in their own work"
      ]
    },
    {
      "question": "Which physician qualities do you admire most, and which least?",
      "tags": [
        "residency",
        "img",
        "patient-story"
      ],
      "key_points": [
        "Admired qualities with an example",
        "Disliked qualities described without naming anyone",
        "How they work to have the first and avoid the second"
      ]
    },
    {
      "question": "Present a recent patient to me as you would on rounds.",
      "tags": [
        "residency",
        "img",
        "patient-story",
        "communication"
      ],
      "key_points": [
        "An organised structure: identification, complaint, history, findings, assessment and plan",
        "Concise and prioritised, with no identifying details",
        "Shows clinical reasoning, not only facts"
      ]
    },
    {
      "question": "Walk me through how you would sign out a patient to the night team.",
      "tags": [
        "residency",
        "img",
        "patient-story",
        "communication"
      ],
      "key_points": [
        "A structured handoff: how sick the patient is, a summary and the to-do list",
        "Clear if-then plans for what could go wrong",
        "Checks that the receiver understood and invites questions"
      ]
    },
    {
      "question": "Your attending asks you a question and you aren't sure of the answer. What do you do?",
      "tags": [
        "residency",
        "img",
        "patient-story"
      ],
      "key_points": [
        "Honest about not knowing",
        "Reasons out loud from what they do know",
        "Looks it up and follows up with the answer"
      ]
    },
    {
      "question": "How would you answer a patient's question if you weren't sure of the answer?",
      "tags": [
        "residency",
        "img",
        "patient-story",
        "communication"
      ],
      "key_points": [
        "Honest without alarming the patient",
        "Finds out from a senior or a reliable source",
        "Comes back with the answer as promised"
      ]
    },
    {
      "question": "How would you break bad news to a family, for example that their child is in a coma?",
      "tags": [
        "residency",
        "img",
        "patient-story",
        "communication"
      ],
      "key_points": [
        "Prepares, finds a private place and checks what the family already knows",
        "Uses plain words, then pauses for emotion and questions",
        "Explains the next steps and the support available"
      ]
    },
    {
      "question": "How would you respond to a patient whose beliefs conflict with the medical evidence?",
      "tags": [
        "residency",
        "img",
        "patient-story",
        "communication"
      ],
      "key_points": [
        "Curious and respectful about where the belief comes from",
        "Shares the evidence plainly, without lecturing",
        "Reaches a shared decision, respects autonomy and follows up"
      ]
    },
    {
      "question": "How would you handle a patient who arrives late for an appointment?",
      "tags": [
        "residency",
        "img",
        "patient-story"
      ],
      "key_points": [
        "Finds out why without judgement",
        "Balances this patient's needs with fairness to the others waiting",
        "Follows clinic policy and makes sure urgent needs are not missed"
      ]
    },
    {
      "question": "What is your idea of the ideal doctor-patient relationship?",
      "tags": [
        "residency",
        "img",
        "patient-story",
        "communication"
      ],
      "key_points": [
        "A partnership built on trust and respect for autonomy",
        "Professional boundaries",
        "An example of a relationship like that"
      ]
    },
    {
      "question": "What does the biopsychosocial model mean to you in practice?",
      "tags": [
        "residency",
        "img",
        "patient-story"
      ],
      "key_points": [
        "Explains the idea in plain words",
        "An example of using it with a patient",
        "Why it matters for outcomes"
      ]
    },
    {
      "question": "Tell me about a time you said something you later regretted.",
      "tags": [
        "residency",
        "img",
        "communication",
        "behavioural"
      ],
      "key_points": [
        "The situation and what they said",
        "How they repaired it",
        "What they now do differently"
      ]
    },
    {
      "question": "Tell me about a time you experienced poor communication and how you handled it.",
      "tags": [
        "residency",
        "img",
        "communication",
        "behavioural"
      ],
      "key_points": [
        "What broke down and its effect",
        "What they did to fix it",
        "A habit they use now to prevent it"
      ]
    },
    {
      "question": "Tell me about a time you had to build rapport quickly with someone.",
      "tags": [
        "residency",
        "img",
        "communication"
      ],
      "key_points": [
        "The situation and why speed mattered",
        "What they did: name, eye contact, curiosity, follow-through",
        "The result"
      ]
    },
    {
      "question": "Tell me about a great team you were part of. What made it work?",
      "tags": [
        "residency",
        "img",
        "teamwork"
      ],
      "key_points": [
        "The team and their own contribution",
        "The qualities that made it effective: trust, clear roles, communication",
        "How they bring those qualities to new teams"
      ]
    },
    {
      "question": "Do you prefer working in a team or on your own?",
      "tags": [
        "residency",
        "img",
        "teamwork"
      ],
      "key_points": [
        "An honest preference",
        "Values teamwork in medicine and can do both",
        "An example of each"
      ]
    },
    {
      "question": "Tell me about a time you worked well in an interdisciplinary team.",
      "tags": [
        "residency",
        "img",
        "teamwork"
      ],
      "key_points": [
        "The team and each role in it",
        "How they communicated and divided the work",
        "The result for the patient"
      ]
    },
    {
      "question": "Tell me about a time you worked with someone from a very different culture.",
      "tags": [
        "residency",
        "img",
        "teamwork",
        "communication"
      ],
      "key_points": [
        "The situation and what was different",
        "How they built understanding",
        "What they learned"
      ]
    },
    {
      "question": "Tell me about a nurse or another team member you learned from.",
      "tags": [
        "residency",
        "img",
        "teamwork"
      ],
      "key_points": [
        "Who they were and their role",
        "What they taught, with an example",
        "How they respect and use that knowledge now"
      ]
    },
    {
      "question": "Tell me about a time you led a team.",
      "tags": [
        "residency",
        "img",
        "leadership"
      ],
      "key_points": [
        "The context and their role",
        "How they led: clear goals, delegation, support",
        "The outcome and what the team said about it"
      ]
    },
    {
      "question": "What qualities does a good leader need?",
      "tags": [
        "residency",
        "img",
        "leadership"
      ],
      "key_points": [
        "Two or three qualities with reasons",
        "An example of a leader who showed them",
        "How they practise them themselves"
      ]
    },
    {
      "question": "Tell me about a leader you admire and why.",
      "tags": [
        "residency",
        "img",
        "leadership"
      ],
      "key_points": [
        "Who and what they did",
        "Why it matters to them",
        "What they have taken from that person"
      ]
    },
    {
      "question": "Tell me about a time you had to delegate.",
      "tags": [
        "residency",
        "img",
        "leadership",
        "teamwork"
      ],
      "key_points": [
        "Why delegation was needed",
        "How they chose the person and made the task clear",
        "How they followed up and what they learned"
      ]
    },
    {
      "question": "Tell me about your experience teaching others.",
      "tags": [
        "residency",
        "img",
        "teaching"
      ],
      "key_points": [
        "What and whom they taught",
        "How they adapted to their learners",
        "Feedback or results"
      ]
    },
    {
      "question": "What is your approach to teaching, and what makes a good teacher?",
      "tags": [
        "residency",
        "img",
        "teaching"
      ],
      "key_points": [
        "Their method: set goals, show, check understanding",
        "Qualities of a good teacher, with an example",
        "How they will teach students as a resident"
      ]
    },
    {
      "question": "Teach me something non-medical in a few minutes.",
      "tags": [
        "residency",
        "img",
        "teaching",
        "curveball"
      ],
      "key_points": [
        "Picks a simple topic they know well",
        "Structures it: why it matters, the steps, then checks understanding",
        "Engaging and within the time"
      ]
    },
    {
      "question": "What would you improve about the education at your medical school?",
      "tags": [
        "residency",
        "img",
        "teaching"
      ],
      "key_points": [
        "One or two specific, constructive ideas",
        "Fair to the school",
        "What they did to make up for it themselves"
      ]
    },
    {
      "question": "What were your best and worst educational experiences?",
      "tags": [
        "residency",
        "img",
        "teaching"
      ],
      "key_points": [
        "Specific examples of each",
        "What made the difference between them",
        "How they now learn and teach because of it"
      ]
    },
    {
      "question": "What medical books or journals do you read?",
      "tags": [
        "residency",
        "img",
        "teaching",
        "research-cv"
      ],
      "key_points": [
        "Real sources they use, named generally",
        "How often and how they use them",
        "A recent article or chapter that changed what they do"
      ]
    },
    {
      "question": "What was the last book you read?",
      "tags": [
        "residency",
        "img",
        "teaching",
        "personal"
      ],
      "key_points": [
        "A real book they can talk about",
        "What they took from it",
        "Brief and genuine"
      ]
    },
    {
      "question": "What do you think is the most important clinical question in medicine today?",
      "tags": [
        "residency",
        "img",
        "teaching",
        "research-cv"
      ],
      "key_points": [
        "A specific question in a field they know",
        "Why it matters for patients",
        "How it might be answered"
      ]
    },
    {
      "question": "Do you plan to make research part of your career?",
      "tags": [
        "residency",
        "img",
        "research-cv",
        "career-goals"
      ],
      "key_points": [
        "An honest answer with their past involvement",
        "What kind of research interests them",
        "How it fits their career plans"
      ]
    },
    {
      "question": "If you had an unlimited budget, what research project would you start?",
      "tags": [
        "residency",
        "img",
        "research-cv"
      ],
      "key_points": [
        "A clear question that matters to patients",
        "A simple design: who, what and how they would measure it",
        "Why they care about it"
      ]
    },
    {
      "question": "Tell me more about the story in your personal statement.",
      "tags": [
        "residency",
        "img",
        "research-cv",
        "personal"
      ],
      "key_points": [
        "Adds detail beyond what they wrote",
        "Why the story matters to them",
        "How it connects to residency"
      ]
    },
    {
      "question": "What does professionalism mean to you?",
      "tags": [
        "residency",
        "img",
        "ethics"
      ],
      "key_points": [
        "Concrete behaviours: reliability, honesty, respect and accountability",
        "An example from their training",
        "How they handle lapses, their own or others'"
      ]
    },
    {
      "question": "Describe a situation where your personal ethics were challenged.",
      "tags": [
        "residency",
        "img",
        "ethics"
      ],
      "key_points": [
        "The situation and the competing values",
        "What they did and why",
        "What they learned"
      ]
    },
    {
      "question": "Tell me about a clinical case that involved an ethical dilemma.",
      "tags": [
        "residency",
        "img",
        "ethics",
        "patient-story"
      ],
      "key_points": [
        "The case without identifying details, and the dilemma",
        "The principles at stake: autonomy, benefit, harm, fairness",
        "How it was resolved and who was involved, such as the senior or the ethics team"
      ]
    },
    {
      "question": "Do physicians have the right to refuse care to patients because of their insurance?",
      "tags": [
        "residency",
        "img",
        "ethics",
        "health-policy"
      ],
      "key_points": [
        "Emergency care regardless of ability to pay",
        "Understands the real pressures on practices and hospitals",
        "Advocates for access and refers patients appropriately"
      ]
    },
    {
      "question": "Tell me about a time you were caught being untruthful and how you handled it.",
      "tags": [
        "residency",
        "img",
        "ethics"
      ],
      "key_points": [
        "An honest example, even a small one",
        "Took responsibility and repaired trust",
        "What changed in their behaviour"
      ]
    },
    {
      "question": "What does health equity mean to you, and what are the barriers to it here?",
      "tags": [
        "residency",
        "img",
        "health-policy"
      ],
      "key_points": [
        "A clear definition in their own words",
        "Specific local barriers, such as access, cost, language or trust",
        "Something they have done or would do about it"
      ]
    },
    {
      "question": "How do social determinants of health affect your patients?",
      "tags": [
        "residency",
        "img",
        "health-policy",
        "patient-story"
      ],
      "key_points": [
        "Names key determinants: housing, income, food, transport, education",
        "A patient example, anonymised",
        "What a resident can do about them"
      ]
    },
    {
      "question": "What is the most pressing issue in healthcare today, and what would you do about it?",
      "tags": [
        "residency",
        "img",
        "health-policy"
      ],
      "key_points": [
        "One issue with specifics",
        "Its effect on patients",
        "Realistic actions, including their own role"
      ]
    },
    {
      "question": "How do you see the delivery of healthcare changing over the next ten years?",
      "tags": [
        "residency",
        "img",
        "health-policy"
      ],
      "key_points": [
        "One or two trends, such as technology, team-based care or value-based payment",
        "Opportunities and risks for patients",
        "How they will adapt"
      ]
    },
    {
      "question": "How would you improve access to healthcare in this country?",
      "tags": [
        "residency",
        "img",
        "health-policy"
      ],
      "key_points": [
        "A specific barrier and a realistic fix",
        "Aware of the trade-offs",
        "What physicians can do locally"
      ]
    },
    {
      "question": "What is your view on single-payer or socialised healthcare?",
      "tags": [
        "residency",
        "img",
        "health-policy"
      ],
      "key_points": [
        "A balanced view that shows they know the basic trade-offs",
        "Centred on what is best for patients",
        "Respectful of other views"
      ]
    },
    {
      "question": "What do you think about the legalisation of marijuana?",
      "tags": [
        "residency",
        "img",
        "health-policy"
      ],
      "key_points": [
        "A balanced view: public health benefits and harms",
        "How they would counsel patients",
        "Respectful of other views"
      ]
    },
    {
      "question": "What do you think about residents forming unions?",
      "tags": [
        "residency",
        "img",
        "health-policy"
      ],
      "key_points": [
        "Understands why residents organise: workload, pay, wellbeing",
        "Considers the effect on training and patient care",
        "A balanced, respectful view"
      ]
    },
    {
      "question": "What is your view on diversity, equity and inclusion in medicine?",
      "tags": [
        "residency",
        "img",
        "health-policy"
      ],
      "key_points": [
        "A thoughtful view with reasons",
        "Its link to patient outcomes and trust",
        "An example from their own experience"
      ]
    },
    {
      "question": "How will you contribute to diversity and cultural understanding in our program?",
      "tags": [
        "residency",
        "img",
        "health-policy",
        "communication"
      ],
      "key_points": [
        "What they bring: background, languages, experiences",
        "How they learn from others' perspectives",
        "Concrete ways to contribute"
      ]
    },
    {
      "question": "What issue matters most to you, and what have you done about it?",
      "tags": [
        "residency",
        "img",
        "health-policy",
        "personal"
      ],
      "key_points": [
        "A specific issue",
        "Concrete actions they have taken",
        "The impact and what is next"
      ]
    },
    {
      "question": "How much of a resident's success depends on the resident, and how much on the program?",
      "tags": [
        "residency",
        "img",
        "health-policy",
        "program-fit"
      ],
      "key_points": [
        "A considered answer that recognises both",
        "What they will take responsibility for",
        "What they need from a program"
      ]
    },
    {
      "question": "Tell me something about yourself that is not on your application.",
      "tags": [
        "residency",
        "img",
        "personal"
      ],
      "key_points": [
        "Something meaningful and true",
        "Shows character relevant to residency",
        "Brief and natural"
      ]
    },
    {
      "question": "What do you do outside medicine?",
      "tags": [
        "residency",
        "img",
        "personal"
      ],
      "key_points": [
        "A genuine interest described with detail",
        "What it gives them: rest, skills, perspective",
        "How they will keep it up during residency"
      ]
    },
    {
      "question": "Tell me more about a hobby on your application.",
      "tags": [
        "residency",
        "img",
        "personal"
      ],
      "key_points": [
        "Depth: how long, how often and how good they are",
        "Why they enjoy it",
        "What it says about them"
      ]
    },
    {
      "question": "What are your core values?",
      "tags": [
        "residency",
        "img",
        "personal",
        "ethics"
      ],
      "key_points": [
        "Two or three values",
        "An example of acting on each",
        "How they guide their practice"
      ]
    },
    {
      "question": "Who is a mentor or role model of yours, and why?",
      "tags": [
        "residency",
        "img",
        "personal"
      ],
      "key_points": [
        "Who they are and how they met",
        "What they learned from them",
        "How it shows in their own work"
      ]
    },
    {
      "question": "What were you like as a child?",
      "tags": [
        "residency",
        "img",
        "personal"
      ],
      "key_points": [
        "A brief, genuine description",
        "A trait that has stayed with them",
        "Links it to who they are now"
      ]
    },
    {
      "question": "What is one thing your family finds irritating about you?",
      "tags": [
        "residency",
        "img",
        "personal",
        "strengths-weaknesses"
      ],
      "key_points": [
        "An honest, light example",
        "Self-aware about its effect on others",
        "Not something that would worry a program"
      ]
    },
    {
      "question": "What is your worst fear?",
      "tags": [
        "residency",
        "img",
        "personal"
      ],
      "key_points": [
        "An honest fear",
        "How it affects them",
        "How they manage it"
      ]
    },
    {
      "question": "What irritates you about other people, and how do you deal with it?",
      "tags": [
        "residency",
        "img",
        "personal",
        "conflict"
      ],
      "key_points": [
        "An honest example, such as lateness or disrespect",
        "How they keep it from affecting their work",
        "How they handle it calmly"
      ]
    },
    {
      "question": "Tell me something exciting about yourself.",
      "tags": [
        "residency",
        "img",
        "personal"
      ],
      "key_points": [
        "A genuinely interesting fact or experience",
        "Told with energy",
        "Something that shows character"
      ]
    },
    {
      "question": "Tell me about your most recent volunteer work and what you learned from it.",
      "tags": [
        "residency",
        "img",
        "personal",
        "health-policy"
      ],
      "key_points": [
        "What they did and for whom",
        "What they learned about the community",
        "How it shapes their practice"
      ]
    },
    {
      "question": "What experience would you tell your high-school self not to miss?",
      "tags": [
        "residency",
        "img",
        "personal",
        "curveball"
      ],
      "key_points": [
        "A genuine experience",
        "Why it mattered",
        "What it says about them"
      ]
    },
    {
      "question": "If you were interviewing yourself, what is the most important question you would ask?",
      "tags": [
        "residency",
        "img",
        "curveball",
        "strengths-weaknesses"
      ],
      "key_points": [
        "A thoughtful question that matters for residency",
        "Answers it honestly",
        "Shows self-awareness"
      ]
    },
    {
      "question": "If you were an animal, what would you be and why?",
      "tags": [
        "residency",
        "img",
        "curveball"
      ],
      "key_points": [
        "Answers quickly and with good humour",
        "Links the choice to a real trait",
        "Ties that trait to how they work"
      ]
    },
    {
      "question": "If you could be any superhero or villain, who would you be?",
      "tags": [
        "residency",
        "img",
        "curveball"
      ],
      "key_points": [
        "A quick, genuine choice",
        "The quality it represents",
        "Brings it back to medicine or teamwork lightly"
      ]
    },
    {
      "question": "Tell me a joke.",
      "tags": [
        "residency",
        "img",
        "curveball"
      ],
      "key_points": [
        "Short and clean",
        "Delivered with ease",
        "Recovers gracefully if it falls flat"
      ]
    },
    {
      "question": "If you could meet any famous person, living or dead, who would it be and why?",
      "tags": [
        "residency",
        "img",
        "curveball"
      ],
      "key_points": [
        "A thoughtful choice",
        "What they would ask or learn",
        "Shows their values"
      ]
    },
    {
      "question": "If you could change one event in history, what would it be?",
      "tags": [
        "residency",
        "img",
        "curveball"
      ],
      "key_points": [
        "A thoughtful choice",
        "The reasoning, including unintended consequences",
        "Kept respectful"
      ]
    },
    {
      "question": "If you were given a million dollars, what would you do with it?",
      "tags": [
        "residency",
        "img",
        "curveball"
      ],
      "key_points": [
        "Honest and specific",
        "Shows priorities: family, education, service",
        "Kept brief"
      ]
    },
    {
      "question": "If your house were on fire, which three things would you save?",
      "tags": [
        "residency",
        "img",
        "curveball"
      ],
      "key_points": [
        "Quick, genuine choices",
        "What they reveal about their values",
        "People and pets first, said simply"
      ]
    },
    {
      "question": "If a genie granted you three wishes, what would they be?",
      "tags": [
        "residency",
        "img",
        "curveball"
      ],
      "key_points": [
        "Balanced: personal, professional and for others",
        "Genuine",
        "Brief"
      ]
    },
    {
      "question": "If your life were a book, what would the title be?",
      "tags": [
        "residency",
        "img",
        "curveball"
      ],
      "key_points": [
        "A creative title",
        "Explains it with a short story",
        "Reflects who they are"
      ]
    },
    {
      "question": "The residents are making a playlist. What song would you add?",
      "tags": [
        "residency",
        "img",
        "curveball"
      ],
      "key_points": [
        "A real song choice",
        "A reason or a memory attached",
        "Light and team-minded"
      ]
    },
    {
      "question": "If you got a tattoo, what would it be?",
      "tags": [
        "residency",
        "img",
        "curveball"
      ],
      "key_points": [
        "A meaningful image or phrase",
        "What it means to them",
        "Kept light"
      ]
    },
    {
      "question": "Would you live on Mars if you could?",
      "tags": [
        "residency",
        "img",
        "curveball"
      ],
      "key_points": [
        "A clear yes or no",
        "Reasoning that shows curiosity or priorities",
        "Brief and good-humoured"
      ]
    },
    {
      "question": "Name two fictional characters you relate to.",
      "tags": [
        "residency",
        "img",
        "curveball"
      ],
      "key_points": [
        "Two characters they know well",
        "The trait they share with each",
        "Brief"
      ]
    },
    {
      "question": "If you could keep only one app on your phone, which would it be?",
      "tags": [
        "residency",
        "img",
        "curveball"
      ],
      "key_points": [
        "A genuine choice",
        "Why, and what it says about their priorities",
        "Brief"
      ]
    },
    {
      "question": "What is your Myers-Briggs type?",
      "tags": [
        "residency",
        "img",
        "curveball",
        "personal"
      ],
      "key_points": [
        "Their type if they know it, or a few general traits",
        "How it shows at work",
        "Doesn't over-identify with a label"
      ]
    },
    {
      "question": "On a scale from 'dumb' to 'lazy', where are you?",
      "tags": [
        "residency",
        "img",
        "curveball"
      ],
      "key_points": [
        "Stays calm and doesn't accept the false choice",
        "Reframes with humour to a real strength",
        "Backs the strength with evidence"
      ]
    },
    {
      "question": "Pick a topic and argue both sides without telling me which side you support.",
      "tags": [
        "residency",
        "img",
        "curveball",
        "communication"
      ],
      "key_points": [
        "Picks a topic suited to the setting",
        "Presents both sides fairly, with reasons",
        "Clear and organised, and stays neutral"
      ]
    }
  ],
  "interviews": [
    {
      "title": "IMG residency: motivation and fit",
      "interviewer_persona": "Dr. Anita Kapoor, program director of a community residency program that trains many international medical graduates. Friendly and curious; wants to know why this specialty and this kind of program, and listens for specifics.",
      "tags": [
        "residency",
        "img",
        "motivation",
        "program-fit"
      ],
      "questions": [
        "Why did you choose this specialty?",
        "What are you looking for in a residency program?",
        "What have you done to make sure this specialty is right for you?",
        "Why do you want to train at a community or for-profit hospital?",
        "What do you think of our mission, and how does your experience fit it?",
        "What questions do you have for us?"
      ]
    },
    {
      "title": "IMG residency: your path",
      "interviewer_persona": "Dr. Anita Kapoor, program director of a community residency program that trains many international medical graduates. Friendly but thorough; walks through the application step by step and asks for dates, roles and evidence.",
      "tags": [
        "residency",
        "img",
        "path-and-gaps"
      ],
      "questions": [
        "Walk me through your journey up to this point.",
        "Tell me about your medical education and why you chose your school.",
        "What clinical experience do you have in this specialty?",
        "Have you taken Step 3, and if not, what is your plan?",
        "Do your test scores reflect your abilities?",
        "What will you do if you don't match this year?"
      ]
    },
    {
      "title": "IMG residency: behavioural",
      "interviewer_persona": "Dr. Anita Kapoor, program director of a community residency program that trains many international medical graduates. Warm but probing; asks for real examples and follows up on what the candidate actually did.",
      "tags": [
        "residency",
        "img",
        "behavioural"
      ],
      "questions": [
        "Tell me about a time you failed.",
        "Tell me about a difficult decision you made in the last year.",
        "Tell me about a time you did the right thing when it was hard.",
        "Tell me about a time you worked effectively under pressure.",
        "Tell me about a time you showed resilience.",
        "Tell me about a time you had to think outside the box to solve a problem."
      ]
    },
    {
      "title": "IMG residency: patients and teams",
      "interviewer_persona": "Dr. Anita Kapoor, program director of a community residency program that trains many international medical graduates. Practical and patient-focused; asks how the candidate talks with patients, families, nurses and co-residents.",
      "tags": [
        "residency",
        "img",
        "communication",
        "teamwork"
      ],
      "questions": [
        "Tell me about your most challenging patient.",
        "How do you deal with an upset or angry patient?",
        "How would you break bad news to a family, for example that their child is in a coma?",
        "A nurse believes your patient needs something you don't think is indicated. How do you handle it?",
        "Tell me about a great team you were part of. What made it work?",
        "How would you deal with a co-resident who isn't doing their share of the work?"
      ]
    },
    {
      "title": "IMG residency: ethics and professionalism",
      "interviewer_persona": "Dr. Anita Kapoor, program director of a community residency program that trains many international medical graduates. Calm and fair; sets out situations and asks what the candidate would do next and why.",
      "tags": [
        "residency",
        "img",
        "ethics"
      ],
      "questions": [
        "What does professionalism mean to you?",
        "Tell me about a clinical case that involved an ethical dilemma.",
        "Your senior resident insists on a treatment plan you think could harm the patient. What do you do?",
        "Do physicians have the right to refuse care to patients because of their insurance?",
        "How would you respond to a patient whose beliefs conflict with the medical evidence?",
        "Tell me about a time you saw bias affect patient care."
      ]
    },
    {
      "title": "IMG residency: the program director's rapid round",
      "interviewer_persona": "Dr. Anita Kapoor, program director of a community residency program that trains many international medical graduates. Brisk and direct; moves quickly through short questions and asks one follow-up to test each answer.",
      "tags": [
        "residency",
        "img",
        "strengths-weaknesses"
      ],
      "questions": [
        "What are your greatest strengths?",
        "What are your red flags?",
        "What part of your CV do you most need to improve?",
        "What do you think will be your biggest challenge in residency?",
        "Tell me something about yourself that is not on your application.",
        "We have a minute left. What would you like us to remember about you?"
      ]
    }
  ]
}$imgbank$;
  v_rubric uuid;
  v_missing int;
  v_absent int;
begin
  -- 1. The rubric, by title (0006 created it).
  select r.id into v_rubric
  from public.rubrics r
  where r.owner_id is null and r.data->>'title' = doc->>'rubric_title'
  order by r.created_at, r.id
  limit 1;
  if v_rubric is null then
    raise exception 'AMI-62: starter rubric % not found; apply 0006 first', doc->>'rubric_title';
  end if;

  -- 2. The questions, by text, in the document's order.
  with src as (
    select q.value as q, q.ordinality as n
    from jsonb_array_elements(doc->'questions') with ordinality as q(value, ordinality)
  ),
  base as (
    select coalesce(min(created_at), now()) as t from public.questions where owner_id is null
  )
  insert into public.questions (owner_id, question, key_points, tags, created_at)
  select null,
         s.q->>'question',
         array(select e from jsonb_array_elements_text(s.q->'key_points') with ordinality as k(e, n)
               order by k.n),
         array(select e from jsonb_array_elements_text(s.q->'tags') with ordinality as t(e, n)
               order by t.n),
         base.t - make_interval(secs => s.n::int)
  from src s cross join base
  where not exists (
    select 1 from public.questions x where x.owner_id is null and x.question = s.q->>'question'
  )
  order by s.n;

  -- 3. The interviews, by title, on that rubric.
  with src as (
    select i.value as iv, i.ordinality as n
    from jsonb_array_elements(doc->'interviews') with ordinality as i(value, ordinality)
  ),
  base as (
    select coalesce(min(created_at), now()) as t from public.interviews where owner_id is null
  )
  insert into public.interviews (owner_id, title, interviewer_persona, rubric_id, tags, created_at)
  select null,
         s.iv->>'title',
         s.iv->>'interviewer_persona',
         v_rubric,
         array(select e from jsonb_array_elements_text(s.iv->'tags') with ordinality as t(e, n)
               order by t.n),
         base.t - make_interval(secs => s.n::int)
  from src s cross join base
  where not exists (
    select 1 from public.interviews x where x.owner_id is null and x.title = s.iv->>'title'
  )
  order by s.n;

  -- 4. The items: each interview's questions at positions 1..n, in the document's order.
  with src as (
    select i.value->>'title' as title, q.ordinality::int as position, q.value #>> '{}' as question
    from jsonb_array_elements(doc->'interviews') with ordinality as i(value, ordinality)
    cross join lateral jsonb_array_elements(i.value->'questions') with ordinality as q(value, ordinality)
  )
  insert into public.interview_items (interview_id, position, question_id)
  select (select min(x.id) from public.interviews x where x.owner_id is null and x.title = s.title),
         s.position,
         (select min(y.id) from public.questions y
          where y.owner_id is null and y.question = s.question)
  from src s
  order by s.title, s.position
  on conflict do nothing;

  -- 5. Every interview has exactly its questions in order, and every bank question is a
  --    starter; otherwise roll everything back.
  with src as (
    select i.value->>'title' as title, q.ordinality::int as position, q.value #>> '{}' as question
    from jsonb_array_elements(doc->'interviews') with ordinality as i(value, ordinality)
    cross join lateral jsonb_array_elements(i.value->'questions') with ordinality as q(value, ordinality)
  )
  select count(*) into v_missing
  from src s
  where not exists (
    select 1
    from public.interview_items it
    join public.interviews x on x.id = it.interview_id
    join public.questions y on y.id = it.question_id
    where x.owner_id is null and x.title = s.title and it.position = s.position
      and y.question = s.question
  );
  select count(*) into v_absent
  from jsonb_array_elements(doc->'questions') as q(value)
  where not exists (
    select 1 from public.questions y
    where y.owner_id is null and y.question = q.value->>'question'
  );
  if v_missing > 0 or v_absent > 0
     or exists (
       select 1
       from jsonb_array_elements(doc->'interviews') as i(value)
       join public.interviews x on x.owner_id is null and x.title = i.value->>'title'
       where (select count(*) from public.interview_items it where it.interview_id = x.id)
             <> jsonb_array_length(i.value->'questions')
     ) then
    raise exception 'AMI-62 IMG question bank incomplete: % item(s) missing or out of order, '
      '% question(s) absent', v_missing, v_absent;
  end if;
end
$migration$;
