-- AMI-46: the owner-approved US residency starters (docs/content/residency-starters.md, approved
-- 2026-10-27), shared with every signed-in user like "General interview": owner_id is null, so
-- they are read-only and editable after "Duplicate to edit" (0002/0003 policies; nothing changes
-- in the schema or the policies).
--
--   rubric      "Residency interview": professionalism 2, communication 2, insight 1, teamwork 1,
--               motivation 1 (`data` = {title, criteria:[{id, name, weight, description}]})
--   questions   44, each with its tags (all carry `residency`) and 3 private key points
--   interviews  8, each with its persona, tags, that rubric and its questions in table order
--
-- The content is the one jsonb document below, exactly as the document has it (key points split
-- on " · "). Nothing uses a generated id: the rubric is found by its title, interviews by title
-- and questions by their text, all among the starters (owner_id is null).
--
-- Idempotent: every row is inserted only when no starter with that title or text exists, and the
-- items use `on conflict do nothing`, so a second run inserts nothing. A final check raises (and
-- the whole block rolls back) unless every interview has exactly its questions in order.
--
-- created_at: one second apart, just before the oldest existing starter of each table, so the
-- lists (newest first) keep "General interview", its questions and its rubric first (the
-- builder preselects the first starter rubric) and show these in the document's order after it.
--
-- Apply: the Manager, through the Supabase connector, after review. Checked locally by
-- backend/scripts/check_migrations.sh (applied twice).

do $migration$
declare
  doc constant jsonb := $residency${
  "rubric": {
    "title": "Residency interview",
    "criteria": [
      {
        "id": "professionalism",
        "name": "Professionalism & ethics",
        "weight": 2,
        "description": "Puts patient safety and dignity first; honest; respects autonomy and confidentiality; owns responsibility and escalates to the right person at the right time."
      },
      {
        "id": "communication",
        "name": "Communication & empathy",
        "weight": 2,
        "description": "Clear, organised and concise; shows empathy in the words they would actually use with a patient or family; checks understanding."
      },
      {
        "id": "insight",
        "name": "Self-awareness & growth",
        "weight": 1,
        "description": "Reflects honestly on their own part and limits; names a concrete lesson and how their practice changed; knows when to ask for help."
      },
      {
        "id": "teamwork",
        "name": "Teamwork",
        "weight": 1,
        "description": "Respects nurses, residents and staff; collaborates; handles disagreement directly and constructively; credits others."
      },
      {
        "id": "motivation",
        "name": "Motivation & fit",
        "weight": 1,
        "description": "Specific, credible reasons for the specialty, the program and (for IMGs) the US; realistic picture of residency; clear goals."
      }
    ]
  },
  "interviews": [
    {
      "title": "Residency: core interview",
      "interviewer_persona": "Dr. Daniel Reyes, associate program director of a university-affiliated residency program. Warm and attentive; asks for real patient stories and follows up when an answer stays general.",
      "tags": [
        "residency",
        "behavioural"
      ],
      "questions": [
        {
          "question": "Tell me about yourself and what brought you to medicine.",
          "tags": [
            "residency",
            "motivation"
          ],
          "key_points": [
            "A short, structured story (past, present, why now), not a CV recital",
            "One or two experiences that shaped them, told concretely",
            "Ends with where they are now and what they want from residency"
          ]
        },
        {
          "question": "Tell me about a patient encounter that stayed with you.",
          "tags": [
            "residency",
            "behavioural"
          ],
          "key_points": [
            "A specific patient (anonymised) and situation",
            "What they did, felt and learned, beyond the medicine",
            "How it changed the way they care for patients"
          ]
        },
        {
          "question": "Describe a time you disagreed with a team member, for example a nurse or a senior resident. How did you handle it?",
          "tags": [
            "residency",
            "teamwork"
          ],
          "key_points": [
            "Describes the other person's view fairly",
            "Raised it directly, privately and respectfully, with the patient's interest central",
            "How it was resolved, and the working relationship afterwards"
          ]
        },
        {
          "question": "Tell me about a mistake you made in a clinical setting and what you did about it.",
          "tags": [
            "residency",
            "behavioural"
          ],
          "key_points": [
            "A real error or near miss, not a disguised strength",
            "Immediate action: patient safety first, told their supervisor, honest disclosure",
            "A concrete change in their practice or the system afterwards"
          ]
        },
        {
          "question": "How do you handle stress, and what do you do when you feel overwhelmed?",
          "tags": [
            "residency",
            "wellbeing"
          ],
          "key_points": [
            "Specific, healthy strategies they actually use",
            "Recognises the warning signs in themselves",
            "Knows when and whom to ask for help, without seeing it as weakness"
          ]
        },
        {
          "question": "Why should we rank you highly?",
          "tags": [
            "residency",
            "motivation"
          ],
          "key_points": [
            "Two or three strengths, each backed by evidence",
            "Tied to what this program values, not generic",
            "Confident without arrogance; ends with commitment"
          ]
        }
      ]
    },
    {
      "title": "Residency: ethics and situational scenarios",
      "interviewer_persona": "Dr. Helen Okafor, a faculty interviewer who runs scenario stations. Calm and neutral; sets out a scenario, then probes the reasoning behind each step without signalling a right answer.",
      "tags": [
        "residency",
        "ethics"
      ],
      "questions": [
        {
          "question": "You notice a fellow resident smells of alcohol at the start of a shift. What do you do?",
          "tags": [
            "residency",
            "ethics"
          ],
          "key_points": [
            "Patient safety first: they should not see patients while possibly impaired",
            "Speaks to the colleague privately and non-judgementally, then escalates to the supervising attending or chief resident",
            "Supports the colleague (e.g. physician health program) rather than gossiping or ignoring it"
          ]
        },
        {
          "question": "An adult patient with full decision-making capacity refuses a blood transfusion that you believe could save their life. How do you approach this?",
          "tags": [
            "residency",
            "ethics"
          ],
          "key_points": [
            "Confirms capacity and that the refusal is informed (risks, benefits, alternatives explained)",
            "Explores the reasons respectfully and offers alternatives (e.g. blood-sparing options)",
            "Respects the competent refusal, involves the senior and ethics or liaison as needed, documents clearly"
          ]
        },
        {
          "question": "A patient's adult son calls and asks you for his mother's diagnosis. She hasn't said who may receive information. What do you do?",
          "tags": [
            "residency",
            "ethics"
          ],
          "key_points": [
            "Does not confirm or share information without the patient's consent (HIPAA)",
            "Responds kindly, explains the limit and offers to ask the patient",
            "Asks the patient whom she wants informed and documents it"
          ]
        },
        {
          "question": "You realise you gave a patient the wrong dose of a medication an hour ago. What do you do?",
          "tags": [
            "residency",
            "ethics"
          ],
          "key_points": [
            "Checks the patient immediately and acts to limit harm",
            "Tells the supervising physician and nurse right away",
            "Honest disclosure to the patient per policy, an incident report, and focus on the system cause"
          ]
        },
        {
          "question": "A senior resident asks you to document an examination you did not perform, to save time. How do you respond?",
          "tags": [
            "residency",
            "ethics",
            "professionalism"
          ],
          "key_points": [
            "Declines clearly: falsifying records is not acceptable",
            "Offers a practical alternative (does the exam now, or documents accurately)",
            "Escalates if the pressure continues, while keeping the working relationship professional"
          ]
        },
        {
          "question": "It is your night on call. Three nurses page you at once: a patient with new chest pain, a request for a sleeping tablet, and a patient whose IV has come out. How do you prioritise?",
          "tags": [
            "residency",
            "situational"
          ],
          "key_points": [
            "Triage by acuity: chest pain first (assess, ECG, vitals, escalate as needed)",
            "Delegates or schedules the less urgent tasks and tells the nurses when they will be seen",
            "Knows when to call the senior for help; closes the loop on every page"
          ]
        }
      ]
    },
    {
      "title": "Residency: program director deep-dive",
      "interviewer_persona": "Dr. Mark Ellison, program director of a busy residency program. Direct and probing; asks about the hard parts of an application and follows up until the answer is specific.",
      "tags": [
        "residency",
        "program director"
      ],
      "questions": [
        {
          "question": "Walk me through your application, and tell me about anything you would like to explain, such as a gap, a low score or a repeated attempt.",
          "tags": [
            "residency",
            "program director"
          ],
          "key_points": [
            "Addresses it directly and briefly, without excuses or blaming others",
            "Takes responsibility and names what they changed",
            "Points to later evidence that it is behind them"
          ]
        },
        {
          "question": "Tell me about your research or a scholarly project. What was your specific role?",
          "tags": [
            "residency",
            "program director",
            "research"
          ],
          "key_points": [
            "Explains the question and why it mattered in plain language",
            "Their own contribution, distinct from the team's",
            "Result or status, and what they learned about the process"
          ]
        },
        {
          "question": "What is your biggest weakness as a future resident?",
          "tags": [
            "residency",
            "program director"
          ],
          "key_points": [
            "A real, relevant weakness, not a disguised strength",
            "Concrete steps already taken to improve it",
            "Evidence the steps are working"
          ]
        },
        {
          "question": "Where do you see yourself in ten years?",
          "tags": [
            "residency",
            "motivation"
          ],
          "key_points": [
            "A realistic direction (fellowship, hospitalist, primary care, academic, community)",
            "How residency gets them there",
            "Flexibility, without sounding undecided"
          ]
        },
        {
          "question": "Why our program, and what would you bring to it?",
          "tags": [
            "residency",
            "motivation"
          ],
          "key_points": [
            "Specific features of the program (curriculum, patients, location, people), not generic praise",
            "How those fit their goals",
            "What they would contribute in return"
          ]
        },
        {
          "question": "Tell me about a time you received critical feedback. How did you respond?",
          "tags": [
            "residency",
            "behavioural"
          ],
          "key_points": [
            "The feedback itself and their honest first reaction",
            "What they did with it in practice",
            "How they now seek feedback"
          ]
        }
      ]
    },
    {
      "title": "Residency for international medical graduates",
      "interviewer_persona": "Dr. Anita Kapoor, program director of a community residency program that trains many international medical graduates. Friendly but thorough; wants specifics about US experience and readiness.",
      "tags": [
        "residency",
        "img"
      ],
      "questions": [
        {
          "question": "Why do you want to train in the United States?",
          "tags": [
            "residency",
            "img",
            "motivation"
          ],
          "key_points": [
            "Specific professional reasons (training structure, specialty, patients, research), not only opportunity",
            "Shows they understand what US residency demands",
            "Long-term plan, stated honestly"
          ]
        },
        {
          "question": "Tell me about your US clinical experience. What did you learn about how care differs from what you trained in?",
          "tags": [
            "residency",
            "img"
          ],
          "key_points": [
            "Type, length and setting of the experience, with their actual role",
            "One or two concrete differences (EHR, team roles, patient autonomy, documentation)",
            "How they adapted, with an example"
          ]
        },
        {
          "question": "What have you been doing since you graduated from medical school?",
          "tags": [
            "residency",
            "img",
            "program director"
          ],
          "key_points": [
            "A clear, honest timeline",
            "Shows they kept clinical skills and knowledge current (USCE, research, exams, work)",
            "Ready to start now, with no loose ends"
          ]
        },
        {
          "question": "How will you adjust to communicating with patients from backgrounds very different from yours?",
          "tags": [
            "residency",
            "img",
            "communication"
          ],
          "key_points": [
            "Concrete strategies: plain language, teach-back, interpreters when needed",
            "Cultural humility; asks rather than assumes",
            "An example of doing this already"
          ]
        },
        {
          "question": "A patient tells you they would rather see a doctor who trained in the US. How do you respond?",
          "tags": [
            "residency",
            "img",
            "situational"
          ],
          "key_points": [
            "Stays calm and professional; does not take it personally or argue",
            "Acknowledges the concern and focuses on the patient's care and questions",
            "Involves the senior or team if the patient still wants a change, with no impact on care"
          ]
        },
        {
          "question": "Will you need visa sponsorship, and where are you in your ECFMG certification?",
          "tags": [
            "residency",
            "img"
          ],
          "key_points": [
            "Answers directly and accurately (e.g. J-1 or H-1B)",
            "Current certification status and any remaining steps with dates",
            "Calm and matter-of-fact; ready to start on time"
          ]
        }
      ]
    },
    {
      "title": "Internal Medicine residency",
      "interviewer_persona": "Dr. Sarah Lindqvist, internal medicine program director at a teaching hospital. Thoughtful and curious; likes complex patients and asks how candidates think.",
      "tags": [
        "residency",
        "internal medicine"
      ],
      "questions": [
        {
          "question": "Why internal medicine?",
          "tags": [
            "residency",
            "internal medicine",
            "motivation"
          ],
          "key_points": [
            "Specific experiences that drew them to the specialty",
            "What they enjoy: complexity, diagnosis, continuity or breadth",
            "How it fits their long-term plan"
          ]
        },
        {
          "question": "Tell me about a patient with several chronic conditions whose care you were involved in. What did you learn?",
          "tags": [
            "residency",
            "internal medicine"
          ],
          "key_points": [
            "The case, concretely: competing problems or polypharmacy",
            "Their role, and how they prioritised and coordinated",
            "What it taught them about whole-patient care"
          ]
        },
        {
          "question": "A patient is ready for discharge but you are worried they won't manage at home. What do you do?",
          "tags": [
            "residency",
            "internal medicine",
            "situational"
          ],
          "key_points": [
            "Identifies the specific risks (medications, mobility, support, follow-up)",
            "Involves the team: case management, social work, PT/OT, family",
            "Teach-back and a clear follow-up plan, and delays discharge if it is unsafe"
          ]
        },
        {
          "question": "Are you interested in a fellowship, hospital medicine or primary care after residency?",
          "tags": [
            "residency",
            "internal medicine",
            "motivation"
          ],
          "key_points": [
            "A current direction with reasons",
            "Open to exploring during residency",
            "How this program supports that path"
          ]
        },
        {
          "question": "Tell me about a time you advocated for a patient.",
          "tags": [
            "residency",
            "internal medicine",
            "behavioural"
          ],
          "key_points": [
            "A concrete situation where the patient's needs were not being met",
            "What they did, and with whom",
            "The outcome and what they learned"
          ]
        }
      ]
    },
    {
      "title": "Family Medicine residency",
      "interviewer_persona": "Dr. James Whitfield, family medicine program director at a community program serving rural and underserved patients. Relaxed and personable; cares about relationships and continuity.",
      "tags": [
        "residency",
        "family medicine"
      ],
      "questions": [
        {
          "question": "Why family medicine?",
          "tags": [
            "residency",
            "family medicine",
            "motivation"
          ],
          "key_points": [
            "Specific experiences, not \"I like everything\"",
            "What draws them: continuity, prevention, whole families, community",
            "What kind of family physician they want to become"
          ]
        },
        {
          "question": "Tell me about a time you cared for a patient over a period of time. What did continuity add?",
          "tags": [
            "residency",
            "family medicine"
          ],
          "key_points": [
            "A patient they followed across visits",
            "How the relationship changed the care or the outcome",
            "What it taught them about primary care"
          ]
        },
        {
          "question": "A patient who smokes says they're not interested in quitting. How do you approach the conversation?",
          "tags": [
            "residency",
            "family medicine",
            "situational"
          ],
          "key_points": [
            "Respectful, non-judgemental; asks permission and explores their reasons",
            "Motivational interviewing: readiness, importance, small steps",
            "Leaves the door open and arranges follow-up"
          ]
        },
        {
          "question": "How would you explain a new diagnosis of type 2 diabetes to a patient with limited health literacy?",
          "tags": [
            "residency",
            "family medicine",
            "communication"
          ],
          "key_points": [
            "Plain language, one or two key points, no jargon",
            "Teach-back to check understanding; involves family if the patient wants",
            "Practical next steps and support (education, follow-up)"
          ]
        },
        {
          "question": "What draws you to working with underserved communities, and what challenges do you expect?",
          "tags": [
            "residency",
            "family medicine",
            "motivation"
          ],
          "key_points": [
            "A concrete experience or reason, not abstract altruism",
            "Realistic challenges: access, cost, trust, social needs",
            "How they would work with the community and the team"
          ]
        }
      ]
    },
    {
      "title": "Pediatrics residency",
      "interviewer_persona": "Dr. Rebecca Moreno, pediatrics program director at a children's hospital. Warm and family-focused; asks how candidates talk to children and parents.",
      "tags": [
        "residency",
        "pediatrics"
      ],
      "questions": [
        {
          "question": "Why pediatrics?",
          "tags": [
            "residency",
            "pediatrics",
            "motivation"
          ],
          "key_points": [
            "Specific experiences with children and families",
            "What they value: growth, prevention, advocacy, family-centred care",
            "Aware of the hard parts too (sick children, worried parents)"
          ]
        },
        {
          "question": "A parent is very anxious and frustrated that their child isn't getting better. How do you handle the conversation?",
          "tags": [
            "residency",
            "pediatrics",
            "communication"
          ],
          "key_points": [
            "Acknowledges the emotion first; listens without becoming defensive",
            "Explains the plan clearly and what to watch for",
            "Involves the parent in decisions; offers follow-up and their senior if needed"
          ]
        },
        {
          "question": "A 15-year-old asks you not to tell their parents something they have shared with you. What do you do?",
          "tags": [
            "residency",
            "pediatrics",
            "ethics"
          ],
          "key_points": [
            "Knows adolescent confidentiality and its limits (risk of serious harm)",
            "Encourages the teen to involve a trusted adult and offers to help",
            "Follows local law and policy and involves the senior; is honest with the teen about what must be shared"
          ]
        },
        {
          "question": "You notice injuries on a child that don't match the explanation given. What do you do?",
          "tags": [
            "residency",
            "pediatrics",
            "ethics"
          ],
          "key_points": [
            "Ensures the child's immediate safety",
            "Knows they are a mandated reporter: report a reasonable suspicion to child protective services; proof is not required",
            "Documents objectively and involves the senior and social work, without confronting the family accusingly"
          ]
        },
        {
          "question": "Tell me about a time you worked with a child or family from a different background from yours.",
          "tags": [
            "residency",
            "pediatrics",
            "behavioural"
          ],
          "key_points": [
            "A concrete situation and what was different",
            "How they adapted: interpreter, cultural humility, asking rather than assuming",
            "What they learned"
          ]
        }
      ]
    },
    {
      "title": "Psychiatry residency",
      "interviewer_persona": "Dr. Michael Tran, psychiatry program director at an academic medical center. Calm and reflective; interested in how candidates relate to patients and look after themselves.",
      "tags": [
        "residency",
        "psychiatry"
      ],
      "questions": [
        {
          "question": "Why psychiatry?",
          "tags": [
            "residency",
            "psychiatry",
            "motivation"
          ],
          "key_points": [
            "Specific experiences, not only \"the brain is fascinating\"",
            "What draws them: the therapeutic relationship, complexity, mind and body",
            "Awareness of the challenges of the field"
          ]
        },
        {
          "question": "Tell me about a patient with mental illness whose care affected you.",
          "tags": [
            "residency",
            "psychiatry"
          ],
          "key_points": [
            "A concrete, anonymised patient story",
            "What they did and how they connected with the patient",
            "What it taught them, including about their own reactions"
          ]
        },
        {
          "question": "A patient on the ward becomes agitated and starts shouting at staff. How do you respond?",
          "tags": [
            "residency",
            "psychiatry",
            "situational"
          ],
          "key_points": [
            "Safety first for the patient, staff and themselves; calls for help early",
            "Verbal de-escalation: calm tone, space, listening, offering choices",
            "Least restrictive options before medication or restraint; reviews the cause afterwards"
          ]
        },
        {
          "question": "During a routine visit, a patient tells you they have been thinking about ending their life. What do you do?",
          "tags": [
            "residency",
            "psychiatry",
            "ethics"
          ],
          "key_points": [
            "Asks directly and calmly about intent, plan, means and protective factors",
            "Does not leave a high-risk patient alone; involves the senior and follows the safety protocol",
            "Builds a safety plan and follow-up; documents"
          ]
        },
        {
          "question": "Psychiatry can be emotionally demanding. How do you look after yourself?",
          "tags": [
            "residency",
            "psychiatry",
            "wellbeing"
          ],
          "key_points": [
            "Specific habits they already practise",
            "Recognises signs of burnout or vicarious trauma",
            "Uses supervision, peers and professional help when needed"
          ]
        }
      ]
    }
  ]
}$residency$;
  v_rubric uuid;
  v_missing int;
begin
  -- 1. The rubric, by title.
  select r.id into v_rubric
  from public.rubrics r
  where r.owner_id is null and r.data->>'title' = doc->'rubric'->>'title'
  order by r.created_at, r.id
  limit 1;
  if v_rubric is null then
    insert into public.rubrics (owner_id, data, created_at)
    select null, doc->'rubric',
           coalesce(min(r.created_at), now()) - interval '1 second'
    from public.rubrics r
    where r.owner_id is null
    returning id into v_rubric;
  end if;

  -- 2. The questions, by text, in the document's order (interview by interview).
  with src as (
    select q.value as q, row_number() over (order by i.ordinality, q.ordinality) as n
    from jsonb_array_elements(doc->'interviews') with ordinality as i(value, ordinality)
    cross join lateral jsonb_array_elements(i.value->'questions') with ordinality as q(value, ordinality)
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
         base.t - make_interval(secs => s.n)
  from src s cross join base
  where not exists (
    select 1 from public.questions x where x.owner_id is null and x.question = s.q->>'question'
  )
  order by s.n;

  -- 3. The interviews, by title, each with the rubric from step 1.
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

  -- 4. The items: each interview's questions at positions 1..n, in table order.
  with src as (
    select i.value->>'title' as title, q.ordinality::int as position, q.value->>'question' as question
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

  -- 5. Every interview has exactly its questions, in order; otherwise roll everything back.
  with src as (
    select i.value->>'title' as title, q.ordinality::int as position, q.value->>'question' as question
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
  if v_missing > 0
     or exists (
       select 1
       from jsonb_array_elements(doc->'interviews') as i(value)
       join public.interviews x on x.owner_id is null and x.title = i.value->>'title'
       where (select count(*) from public.interview_items it where it.interview_id = x.id)
             <> jsonb_array_length(i.value->'questions')
     ) then
    raise exception 'AMI-46 residency starters incomplete: % item(s) missing or out of order',
      v_missing;
  end if;
end
$migration$;
