-- AMI-64: interview types (docs/content/interview-types.md, 2026-11-05).
--
--   tags        adds pd-interview / resident-interview / faculty-interview / chair-interview to
--               the 241 residency starter questions (0006 + 0007) and the 14 residency starter
--               interviews, by the rule in the doc; no text or key points change, and the general
--               interview and its questions get none
--   template    the IMG Residency Template: 4 new interviews (PD, resident, faculty, chair) of 6
--               questions, tagged img-residency-template, on the "Residency interview" rubric
--   ask_questions  a new read-only starter table: the questions a candidate can ask, with who
--               to ask (the four tags); any signed-in user can read it, nobody can write it
--               through the Data API
--
-- The content is the one jsonb document below, exactly as the doc has it. Rows are found by
-- question text or interview title among the starters (owner_id is null), never by a generated
-- id. Idempotent: a tag is appended only when missing, interviews and ask_questions are inserted
-- only when absent (`on conflict do nothing`), the table is created if missing and its policy
-- dropped and re-created, so a second run changes nothing. A first check raises unless every
-- starter it tags is there; a final check raises unless every row matches the document. Run it
-- in one transaction, so either check rolls everything back.
--
-- Needs 0006 and 0007. Apply: the Manager, through the Supabase connector, after review. Checked
-- locally by backend/scripts/check_migrations.sh (applied twice).

create table if not exists public.ask_questions (
  id          bigint generated always as identity primary key,
  text        text not null,
  who         text[] not null,
  created_at  timestamptz not null default now(),
  constraint ask_questions_text_unique unique (text),
  constraint ask_questions_text_length_check check (char_length(text) between 1 and 500),
  constraint ask_questions_who_check check (
    cardinality(who) between 1 and 4
    and who <@ array['pd-interview', 'resident-interview', 'faculty-interview',
                     'chair-interview']::text[]
  )
);
alter table public.ask_questions enable row level security;
drop policy if exists "ask_questions: signed-in select" on public.ask_questions;
create policy "ask_questions: signed-in select" on public.ask_questions
  for select to authenticated using (true);
revoke all on public.ask_questions from anon, authenticated;
grant select on public.ask_questions to authenticated;

do $migration$
declare
  doc constant jsonb := $types${
  "rubric_title": "Residency interview",
  "question_types": [
    {
      "question": "Tell me about yourself and what brought you to medicine.",
      "types": [
        "pd-interview"
      ]
    },
    {
      "question": "Tell me about a patient encounter that stayed with you.",
      "types": [
        "pd-interview",
        "faculty-interview"
      ]
    },
    {
      "question": "Describe a time you disagreed with a team member, for example a nurse or a senior resident. How did you handle it?",
      "types": [
        "pd-interview",
        "resident-interview"
      ]
    },
    {
      "question": "Tell me about a mistake you made in a clinical setting and what you did about it.",
      "types": [
        "pd-interview",
        "faculty-interview"
      ]
    },
    {
      "question": "How do you handle stress, and what do you do when you feel overwhelmed?",
      "types": [
        "pd-interview",
        "resident-interview"
      ]
    },
    {
      "question": "Why should we rank you highly?",
      "types": [
        "pd-interview"
      ]
    },
    {
      "question": "You notice a fellow resident smells of alcohol at the start of a shift. What do you do?",
      "types": [
        "faculty-interview"
      ]
    },
    {
      "question": "An adult patient with full decision-making capacity refuses a blood transfusion that you believe could save their life. How do you approach this?",
      "types": [
        "faculty-interview"
      ]
    },
    {
      "question": "A patient's adult son calls and asks you for his mother's diagnosis. She hasn't said who may receive information. What do you do?",
      "types": [
        "faculty-interview"
      ]
    },
    {
      "question": "You realise you gave a patient the wrong dose of a medication an hour ago. What do you do?",
      "types": [
        "faculty-interview"
      ]
    },
    {
      "question": "A senior resident asks you to document an examination you did not perform, to save time. How do you respond?",
      "types": [
        "faculty-interview"
      ]
    },
    {
      "question": "It is your night on call. Three nurses page you at once: a patient with new chest pain, a request for a sleeping tablet, and a patient whose IV has come out. How do you prioritise?",
      "types": [
        "faculty-interview"
      ]
    },
    {
      "question": "Walk me through your application, and tell me about anything you would like to explain, such as a gap, a low score or a repeated attempt.",
      "types": [
        "pd-interview"
      ]
    },
    {
      "question": "Tell me about your research or a scholarly project. What was your specific role?",
      "types": [
        "pd-interview",
        "faculty-interview"
      ]
    },
    {
      "question": "What is your biggest weakness as a future resident?",
      "types": [
        "pd-interview"
      ]
    },
    {
      "question": "Where do you see yourself in ten years?",
      "types": [
        "pd-interview"
      ]
    },
    {
      "question": "Why our program, and what would you bring to it?",
      "types": [
        "pd-interview"
      ]
    },
    {
      "question": "Tell me about a time you received critical feedback. How did you respond?",
      "types": [
        "pd-interview",
        "faculty-interview"
      ]
    },
    {
      "question": "Why do you want to train in the United States?",
      "types": [
        "pd-interview"
      ]
    },
    {
      "question": "Tell me about your US clinical experience. What did you learn about how care differs from what you trained in?",
      "types": [
        "pd-interview"
      ]
    },
    {
      "question": "What have you been doing since you graduated from medical school?",
      "types": [
        "pd-interview"
      ]
    },
    {
      "question": "How will you adjust to communicating with patients from backgrounds very different from yours?",
      "types": [
        "pd-interview",
        "faculty-interview"
      ]
    },
    {
      "question": "A patient tells you they would rather see a doctor who trained in the US. How do you respond?",
      "types": [
        "pd-interview",
        "faculty-interview"
      ]
    },
    {
      "question": "Will you need visa sponsorship, and where are you in your ECFMG certification?",
      "types": [
        "pd-interview"
      ]
    },
    {
      "question": "Why internal medicine?",
      "types": [
        "pd-interview"
      ]
    },
    {
      "question": "Tell me about a patient with several chronic conditions whose care you were involved in. What did you learn?",
      "types": [
        "pd-interview"
      ]
    },
    {
      "question": "A patient is ready for discharge but you are worried they won't manage at home. What do you do?",
      "types": [
        "pd-interview",
        "faculty-interview"
      ]
    },
    {
      "question": "Are you interested in a fellowship, hospital medicine or primary care after residency?",
      "types": [
        "pd-interview"
      ]
    },
    {
      "question": "Tell me about a time you advocated for a patient.",
      "types": [
        "pd-interview",
        "faculty-interview"
      ]
    },
    {
      "question": "Why family medicine?",
      "types": [
        "pd-interview"
      ]
    },
    {
      "question": "Tell me about a time you cared for a patient over a period of time. What did continuity add?",
      "types": [
        "pd-interview"
      ]
    },
    {
      "question": "A patient who smokes says they're not interested in quitting. How do you approach the conversation?",
      "types": [
        "pd-interview",
        "faculty-interview"
      ]
    },
    {
      "question": "How would you explain a new diagnosis of type 2 diabetes to a patient with limited health literacy?",
      "types": [
        "pd-interview",
        "faculty-interview"
      ]
    },
    {
      "question": "What draws you to working with underserved communities, and what challenges do you expect?",
      "types": [
        "pd-interview"
      ]
    },
    {
      "question": "Why pediatrics?",
      "types": [
        "pd-interview"
      ]
    },
    {
      "question": "A parent is very anxious and frustrated that their child isn't getting better. How do you handle the conversation?",
      "types": [
        "pd-interview",
        "faculty-interview"
      ]
    },
    {
      "question": "A 15-year-old asks you not to tell their parents something they have shared with you. What do you do?",
      "types": [
        "pd-interview",
        "faculty-interview"
      ]
    },
    {
      "question": "You notice injuries on a child that don't match the explanation given. What do you do?",
      "types": [
        "pd-interview",
        "faculty-interview"
      ]
    },
    {
      "question": "Tell me about a time you worked with a child or family from a different background from yours.",
      "types": [
        "pd-interview",
        "faculty-interview"
      ]
    },
    {
      "question": "Why psychiatry?",
      "types": [
        "pd-interview"
      ]
    },
    {
      "question": "Tell me about a patient with mental illness whose care affected you.",
      "types": [
        "pd-interview"
      ]
    },
    {
      "question": "A patient on the ward becomes agitated and starts shouting at staff. How do you respond?",
      "types": [
        "pd-interview",
        "faculty-interview"
      ]
    },
    {
      "question": "During a routine visit, a patient tells you they have been thinking about ending their life. What do you do?",
      "types": [
        "pd-interview",
        "faculty-interview"
      ]
    },
    {
      "question": "Psychiatry can be emotionally demanding. How do you look after yourself?",
      "types": [
        "pd-interview",
        "resident-interview"
      ]
    },
    {
      "question": "Why did you choose this specialty?",
      "types": [
        "pd-interview"
      ]
    },
    {
      "question": "What have you done to make sure this specialty is right for you?",
      "types": [
        "pd-interview"
      ]
    },
    {
      "question": "How did lifestyle considerations factor into your choice of specialty?",
      "types": [
        "pd-interview"
      ]
    },
    {
      "question": "What do you see as the best and the hardest parts of this specialty?",
      "types": [
        "pd-interview"
      ]
    },
    {
      "question": "What will be the toughest part of this specialty for you personally?",
      "types": [
        "pd-interview"
      ]
    },
    {
      "question": "Why would you be good in this specialty?",
      "types": [
        "pd-interview"
      ]
    },
    {
      "question": "What makes an ideal doctor in this specialty?",
      "types": [
        "pd-interview"
      ]
    },
    {
      "question": "What challenges will this specialty face in the next ten years?",
      "types": [
        "pd-interview",
        "chair-interview"
      ]
    },
    {
      "question": "What motivates you?",
      "types": [
        "pd-interview",
        "resident-interview"
      ]
    },
    {
      "question": "What are you passionate about?",
      "types": [
        "pd-interview",
        "resident-interview"
      ]
    },
    {
      "question": "If you hadn't chosen medicine, what would you be doing?",
      "types": [
        "pd-interview",
        "resident-interview"
      ]
    },
    {
      "question": "What are you looking for in a residency program?",
      "types": [
        "pd-interview",
        "resident-interview"
      ]
    },
    {
      "question": "What do you look for in a program director or an attending?",
      "types": [
        "pd-interview",
        "resident-interview",
        "faculty-interview"
      ]
    },
    {
      "question": "What do you know about this city, and what are you looking forward to about living here?",
      "types": [
        "pd-interview",
        "resident-interview"
      ]
    },
    {
      "question": "Do you have any ties to this area?",
      "types": [
        "pd-interview",
        "resident-interview"
      ]
    },
    {
      "question": "How did you learn about this program?",
      "types": [
        "pd-interview",
        "resident-interview"
      ]
    },
    {
      "question": "What do you think of our mission, and how does your experience fit it?",
      "types": [
        "pd-interview",
        "resident-interview"
      ]
    },
    {
      "question": "What do you see as the strengths of this program, and what would you change?",
      "types": [
        "pd-interview",
        "resident-interview"
      ]
    },
    {
      "question": "How would you shape the curriculum here?",
      "types": [
        "pd-interview",
        "resident-interview",
        "faculty-interview"
      ]
    },
    {
      "question": "What kind of colleagues are you looking for?",
      "types": [
        "pd-interview",
        "resident-interview"
      ]
    },
    {
      "question": "Why do you want to train at a community or for-profit hospital?",
      "types": [
        "pd-interview",
        "resident-interview"
      ]
    },
    {
      "question": "What questions do you have for us?",
      "types": [
        "pd-interview",
        "resident-interview"
      ]
    },
    {
      "question": "We have a minute left. What would you like us to remember about you?",
      "types": [
        "pd-interview",
        "resident-interview"
      ]
    },
    {
      "question": "Are you interested in academic medicine or clinical practice?",
      "types": [
        "pd-interview",
        "chair-interview"
      ]
    },
    {
      "question": "What skills do you most want to develop during residency?",
      "types": [
        "pd-interview",
        "chair-interview"
      ]
    },
    {
      "question": "What kind of legacy do you want to leave?",
      "types": [
        "pd-interview",
        "resident-interview",
        "chair-interview"
      ]
    },
    {
      "question": "Looking back at the end of your career, what do you think you might regret?",
      "types": [
        "pd-interview",
        "resident-interview",
        "chair-interview"
      ]
    },
    {
      "question": "How do you see your role as a physician fitting with your role in the community?",
      "types": [
        "pd-interview",
        "chair-interview"
      ]
    },
    {
      "question": "What will you do differently when you become an attending?",
      "types": [
        "pd-interview",
        "chair-interview"
      ]
    },
    {
      "question": "Walk me through your journey up to this point.",
      "types": [
        "pd-interview"
      ]
    },
    {
      "question": "What was a defining moment or turning point in your medical journey?",
      "types": [
        "pd-interview",
        "faculty-interview"
      ]
    },
    {
      "question": "Tell me about your medical education and why you chose your school.",
      "types": [
        "pd-interview"
      ]
    },
    {
      "question": "What have you learned about yourself from your previous jobs?",
      "types": [
        "pd-interview"
      ]
    },
    {
      "question": "How have your past experiences prepared you for the demands of residency?",
      "types": [
        "pd-interview"
      ]
    },
    {
      "question": "How prepared are you to care for the patients and conditions we see here?",
      "types": [
        "pd-interview"
      ]
    },
    {
      "question": "Have you taken Step 3, and if not, what is your plan?",
      "types": [
        "pd-interview"
      ]
    },
    {
      "question": "Do your test scores reflect your abilities?",
      "types": [
        "pd-interview"
      ]
    },
    {
      "question": "Did you have any academic challenges during medical school?",
      "types": [
        "pd-interview"
      ]
    },
    {
      "question": "What was the hardest part of medical school for you?",
      "types": [
        "pd-interview"
      ]
    },
    {
      "question": "If you failed an important exam, what would you do?",
      "types": [
        "pd-interview",
        "resident-interview"
      ]
    },
    {
      "question": "What will you do if you don't match this year?",
      "types": [
        "pd-interview"
      ]
    },
    {
      "question": "How do you rank in your class?",
      "types": [
        "pd-interview"
      ]
    },
    {
      "question": "What rotation are you on now, and what are you learning from it?",
      "types": [
        "pd-interview"
      ]
    },
    {
      "question": "Tell me about your typical workday.",
      "types": [
        "pd-interview"
      ]
    },
    {
      "question": "What clinical experience do you have in this specialty?",
      "types": [
        "pd-interview"
      ]
    },
    {
      "question": "Tell me about your experience with procedures.",
      "types": [
        "pd-interview"
      ]
    },
    {
      "question": "What experience do you have with electronic health records?",
      "types": [
        "pd-interview"
      ]
    },
    {
      "question": "What languages do you speak, and how have you used them with patients?",
      "types": [
        "pd-interview",
        "faculty-interview"
      ]
    },
    {
      "question": "What gaps were there in your medical training, and how have you addressed them?",
      "types": [
        "pd-interview"
      ]
    },
    {
      "question": "How have you grown since you started medical school?",
      "types": [
        "resident-interview",
        "faculty-interview"
      ]
    },
    {
      "question": "Tell me about a hardship you have faced outside medicine.",
      "types": [
        "resident-interview",
        "faculty-interview"
      ]
    },
    {
      "question": "Tell me about a time you showed resilience.",
      "types": [
        "pd-interview",
        "resident-interview",
        "faculty-interview"
      ]
    },
    {
      "question": "Tell me about a time you failed.",
      "types": [
        "pd-interview",
        "faculty-interview"
      ]
    },
    {
      "question": "Tell me about a difficult decision you made in the last year.",
      "types": [
        "pd-interview",
        "faculty-interview"
      ]
    },
    {
      "question": "Tell me about a time something didn't go according to plan.",
      "types": [
        "faculty-interview"
      ]
    },
    {
      "question": "Tell me about a time you had to think outside the box to solve a problem.",
      "types": [
        "pd-interview",
        "faculty-interview"
      ]
    },
    {
      "question": "Tell me about a time you made a personal sacrifice for a patient.",
      "types": [
        "faculty-interview"
      ]
    },
    {
      "question": "What is the greatest sacrifice you have made to get where you are?",
      "types": [
        "resident-interview",
        "faculty-interview"
      ]
    },
    {
      "question": "Tell me about a time you went above and beyond for a patient.",
      "types": [
        "faculty-interview"
      ]
    },
    {
      "question": "Tell me about a time you did the right thing when it was hard.",
      "types": [
        "pd-interview",
        "faculty-interview"
      ]
    },
    {
      "question": "Tell me about a time you misjudged someone and changed your mind.",
      "types": [
        "faculty-interview"
      ]
    },
    {
      "question": "Tell me about a time you had to overcome your own bias.",
      "types": [
        "faculty-interview"
      ]
    },
    {
      "question": "Tell me about a time you saw bias affect patient care.",
      "types": [
        "pd-interview",
        "faculty-interview"
      ]
    },
    {
      "question": "What is the achievement you are most proud of?",
      "types": [
        "resident-interview",
        "faculty-interview"
      ]
    },
    {
      "question": "Tell me about a time you worked effectively under pressure.",
      "types": [
        "pd-interview",
        "resident-interview",
        "faculty-interview"
      ]
    },
    {
      "question": "What do you do when your schedule is suddenly interrupted?",
      "types": [
        "resident-interview",
        "faculty-interview"
      ]
    },
    {
      "question": "Have you always done the best work you are capable of?",
      "types": [
        "pd-interview",
        "faculty-interview"
      ]
    },
    {
      "question": "Tell me about a time you had to work with someone you didn't get along with.",
      "types": [
        "resident-interview",
        "faculty-interview"
      ]
    },
    {
      "question": "How would you deal with a co-resident who isn't doing their share of the work?",
      "types": [
        "pd-interview",
        "resident-interview",
        "faculty-interview"
      ]
    },
    {
      "question": "Tell me about a time you were upset by a colleague's or a faculty member's behaviour.",
      "types": [
        "faculty-interview"
      ]
    },
    {
      "question": "Tell me about a time you handled conflict as a leader.",
      "types": [
        "faculty-interview",
        "chair-interview"
      ]
    },
    {
      "question": "Tell me about a time a medical team wasn't working well together.",
      "types": [
        "resident-interview",
        "faculty-interview"
      ]
    },
    {
      "question": "Tell me about a time you had a difference of opinion and persuaded the other person.",
      "types": [
        "faculty-interview"
      ]
    },
    {
      "question": "Your senior resident insists on a treatment plan you think could harm the patient. What do you do?",
      "types": [
        "pd-interview",
        "faculty-interview"
      ]
    },
    {
      "question": "A nurse believes your patient needs something you don't think is indicated. How do you handle it?",
      "types": [
        "pd-interview",
        "resident-interview",
        "faculty-interview"
      ]
    },
    {
      "question": "Have you had difficulty getting along with supervisors or coworkers?",
      "types": [
        "faculty-interview"
      ]
    },
    {
      "question": "Tell me about a challenging conversation you witnessed with a patient or between colleagues.",
      "types": [
        "faculty-interview"
      ]
    },
    {
      "question": "What types of people do you find difficult to work with?",
      "types": [
        "resident-interview",
        "faculty-interview"
      ]
    },
    {
      "question": "Was there a time on rotations when you didn't feel part of the team? How did you handle it?",
      "types": [
        "resident-interview",
        "faculty-interview"
      ]
    },
    {
      "question": "What feedback have you heard most often?",
      "types": [
        "pd-interview"
      ]
    },
    {
      "question": "Tell me about feedback that surprised you.",
      "types": [
        "pd-interview"
      ]
    },
    {
      "question": "Tell me about an evaluation you disagreed with.",
      "types": [
        "pd-interview"
      ]
    },
    {
      "question": "What might your last resident or attending want to change about your work habits?",
      "types": [
        "pd-interview"
      ]
    },
    {
      "question": "What challenges do you expect in balancing your professional and personal life?",
      "types": [
        "resident-interview"
      ]
    },
    {
      "question": "When are you least efficient or effective?",
      "types": [
        "pd-interview",
        "resident-interview"
      ]
    },
    {
      "question": "If a patient had a bad outcome, how would it affect you, and how would you cope?",
      "types": [
        "resident-interview",
        "faculty-interview"
      ]
    },
    {
      "question": "How will you deal with the possibility of being sued?",
      "types": [
        "resident-interview",
        "faculty-interview"
      ]
    },
    {
      "question": "What are your greatest strengths?",
      "types": [
        "pd-interview"
      ]
    },
    {
      "question": "What do you think will be your biggest challenge in residency?",
      "types": [
        "pd-interview"
      ]
    },
    {
      "question": "If you could change one thing about your personality, what would it be?",
      "types": [
        "pd-interview",
        "resident-interview"
      ]
    },
    {
      "question": "What part of your CV do you most need to improve?",
      "types": [
        "pd-interview",
        "faculty-interview"
      ]
    },
    {
      "question": "What misconceptions do people have about you?",
      "types": [
        "pd-interview",
        "resident-interview"
      ]
    },
    {
      "question": "What will make you a good resident?",
      "types": [
        "pd-interview"
      ]
    },
    {
      "question": "What are your red flags?",
      "types": [
        "pd-interview"
      ]
    },
    {
      "question": "How would your friends and colleagues describe you?",
      "types": [
        "pd-interview",
        "resident-interview"
      ]
    },
    {
      "question": "Describe yourself in three words.",
      "types": [
        "pd-interview",
        "resident-interview"
      ]
    },
    {
      "question": "How would you describe your personality?",
      "types": [
        "pd-interview",
        "resident-interview"
      ]
    },
    {
      "question": "How would you describe your decision-making style?",
      "types": [
        "pd-interview"
      ]
    },
    {
      "question": "Describe your emotional approach to patients.",
      "types": [
        "pd-interview",
        "faculty-interview"
      ]
    },
    {
      "question": "Would you describe yourself as a lifelong learner?",
      "types": [
        "pd-interview",
        "faculty-interview"
      ]
    },
    {
      "question": "Tell me about your most challenging patient.",
      "types": [
        "pd-interview",
        "faculty-interview"
      ]
    },
    {
      "question": "How do you deal with an upset or angry patient?",
      "types": [
        "pd-interview",
        "faculty-interview"
      ]
    },
    {
      "question": "Tell me about a patient encounter where you had to show empathy.",
      "types": [
        "faculty-interview"
      ]
    },
    {
      "question": "Tell me about an emotionally difficult patient encounter.",
      "types": [
        "resident-interview",
        "faculty-interview"
      ]
    },
    {
      "question": "Tell me about an interesting case and what you learned from it.",
      "types": [
        "faculty-interview"
      ]
    },
    {
      "question": "Tell me about a clinical situation that didn't go as well as you would have liked.",
      "types": [
        "faculty-interview"
      ]
    },
    {
      "question": "Describe a clinical situation you handled well.",
      "types": [
        "faculty-interview"
      ]
    },
    {
      "question": "Describe a particularly meaningful experience during your medical training.",
      "types": [
        "faculty-interview"
      ]
    },
    {
      "question": "Tell me about a time in medicine when you didn't like what you saw.",
      "types": [
        "faculty-interview"
      ]
    },
    {
      "question": "Tell me about a time a patient had cultural or other barriers to shared decision-making.",
      "types": [
        "faculty-interview"
      ]
    },
    {
      "question": "Tell me about a time you helped a patient through a difficult social situation.",
      "types": [
        "faculty-interview",
        "chair-interview"
      ]
    },
    {
      "question": "What kinds of patients do you find hardest to relate to, and how do you build rapport with them?",
      "types": [
        "faculty-interview"
      ]
    },
    {
      "question": "Tell me about a time your medical team showed you compassion.",
      "types": [
        "resident-interview",
        "faculty-interview"
      ]
    },
    {
      "question": "How do you approach complex patients?",
      "types": [
        "faculty-interview"
      ]
    },
    {
      "question": "What are your favourite and least favourite chief complaints?",
      "types": [
        "resident-interview",
        "faculty-interview"
      ]
    },
    {
      "question": "What were your favourite and least favourite rotations?",
      "types": [
        "pd-interview",
        "faculty-interview"
      ]
    },
    {
      "question": "Tell me about the best teacher or attending you have had.",
      "types": [
        "faculty-interview"
      ]
    },
    {
      "question": "Which physician qualities do you admire most, and which least?",
      "types": [
        "faculty-interview"
      ]
    },
    {
      "question": "Present a recent patient to me as you would on rounds.",
      "types": [
        "faculty-interview"
      ]
    },
    {
      "question": "Walk me through how you would sign out a patient to the night team.",
      "types": [
        "faculty-interview"
      ]
    },
    {
      "question": "Your attending asks you a question and you aren't sure of the answer. What do you do?",
      "types": [
        "faculty-interview"
      ]
    },
    {
      "question": "How would you answer a patient's question if you weren't sure of the answer?",
      "types": [
        "faculty-interview"
      ]
    },
    {
      "question": "How would you break bad news to a family, for example that their child is in a coma?",
      "types": [
        "pd-interview",
        "faculty-interview"
      ]
    },
    {
      "question": "How would you respond to a patient whose beliefs conflict with the medical evidence?",
      "types": [
        "pd-interview",
        "faculty-interview"
      ]
    },
    {
      "question": "How would you handle a patient who arrives late for an appointment?",
      "types": [
        "faculty-interview"
      ]
    },
    {
      "question": "What is your idea of the ideal doctor-patient relationship?",
      "types": [
        "faculty-interview"
      ]
    },
    {
      "question": "What does the biopsychosocial model mean to you in practice?",
      "types": [
        "faculty-interview"
      ]
    },
    {
      "question": "Tell me about a time you said something you later regretted.",
      "types": [
        "faculty-interview"
      ]
    },
    {
      "question": "Tell me about a time you experienced poor communication and how you handled it.",
      "types": [
        "faculty-interview"
      ]
    },
    {
      "question": "Tell me about a time you had to build rapport quickly with someone.",
      "types": [
        "faculty-interview"
      ]
    },
    {
      "question": "Tell me about a great team you were part of. What made it work?",
      "types": [
        "pd-interview",
        "resident-interview"
      ]
    },
    {
      "question": "Do you prefer working in a team or on your own?",
      "types": [
        "resident-interview"
      ]
    },
    {
      "question": "Tell me about a time you worked well in an interdisciplinary team.",
      "types": [
        "resident-interview"
      ]
    },
    {
      "question": "Tell me about a time you worked with someone from a very different culture.",
      "types": [
        "resident-interview",
        "faculty-interview"
      ]
    },
    {
      "question": "Tell me about a nurse or another team member you learned from.",
      "types": [
        "resident-interview"
      ]
    },
    {
      "question": "Tell me about a time you led a team.",
      "types": [
        "chair-interview"
      ]
    },
    {
      "question": "What qualities does a good leader need?",
      "types": [
        "chair-interview"
      ]
    },
    {
      "question": "Tell me about a leader you admire and why.",
      "types": [
        "chair-interview"
      ]
    },
    {
      "question": "Tell me about a time you had to delegate.",
      "types": [
        "resident-interview",
        "chair-interview"
      ]
    },
    {
      "question": "Tell me about your experience teaching others.",
      "types": [
        "faculty-interview"
      ]
    },
    {
      "question": "What is your approach to teaching, and what makes a good teacher?",
      "types": [
        "faculty-interview"
      ]
    },
    {
      "question": "Teach me something non-medical in a few minutes.",
      "types": [
        "resident-interview",
        "faculty-interview"
      ]
    },
    {
      "question": "What would you improve about the education at your medical school?",
      "types": [
        "faculty-interview"
      ]
    },
    {
      "question": "What were your best and worst educational experiences?",
      "types": [
        "faculty-interview"
      ]
    },
    {
      "question": "What medical books or journals do you read?",
      "types": [
        "faculty-interview"
      ]
    },
    {
      "question": "What was the last book you read?",
      "types": [
        "resident-interview",
        "faculty-interview"
      ]
    },
    {
      "question": "What do you think is the most important clinical question in medicine today?",
      "types": [
        "faculty-interview"
      ]
    },
    {
      "question": "Do you plan to make research part of your career?",
      "types": [
        "pd-interview",
        "faculty-interview",
        "chair-interview"
      ]
    },
    {
      "question": "If you had an unlimited budget, what research project would you start?",
      "types": [
        "faculty-interview"
      ]
    },
    {
      "question": "Tell me more about the story in your personal statement.",
      "types": [
        "resident-interview",
        "faculty-interview"
      ]
    },
    {
      "question": "What does professionalism mean to you?",
      "types": [
        "pd-interview",
        "faculty-interview"
      ]
    },
    {
      "question": "Describe a situation where your personal ethics were challenged.",
      "types": [
        "faculty-interview"
      ]
    },
    {
      "question": "Tell me about a clinical case that involved an ethical dilemma.",
      "types": [
        "pd-interview",
        "faculty-interview"
      ]
    },
    {
      "question": "Do physicians have the right to refuse care to patients because of their insurance?",
      "types": [
        "pd-interview",
        "faculty-interview",
        "chair-interview"
      ]
    },
    {
      "question": "Tell me about a time you were caught being untruthful and how you handled it.",
      "types": [
        "faculty-interview"
      ]
    },
    {
      "question": "What does health equity mean to you, and what are the barriers to it here?",
      "types": [
        "chair-interview"
      ]
    },
    {
      "question": "How do social determinants of health affect your patients?",
      "types": [
        "faculty-interview",
        "chair-interview"
      ]
    },
    {
      "question": "What is the most pressing issue in healthcare today, and what would you do about it?",
      "types": [
        "chair-interview"
      ]
    },
    {
      "question": "How do you see the delivery of healthcare changing over the next ten years?",
      "types": [
        "chair-interview"
      ]
    },
    {
      "question": "How would you improve access to healthcare in this country?",
      "types": [
        "chair-interview"
      ]
    },
    {
      "question": "What is your view on single-payer or socialised healthcare?",
      "types": [
        "chair-interview"
      ]
    },
    {
      "question": "What do you think about the legalisation of marijuana?",
      "types": [
        "chair-interview"
      ]
    },
    {
      "question": "What do you think about residents forming unions?",
      "types": [
        "chair-interview"
      ]
    },
    {
      "question": "What is your view on diversity, equity and inclusion in medicine?",
      "types": [
        "chair-interview"
      ]
    },
    {
      "question": "How will you contribute to diversity and cultural understanding in our program?",
      "types": [
        "faculty-interview",
        "chair-interview"
      ]
    },
    {
      "question": "What issue matters most to you, and what have you done about it?",
      "types": [
        "resident-interview",
        "chair-interview"
      ]
    },
    {
      "question": "How much of a resident's success depends on the resident, and how much on the program?",
      "types": [
        "pd-interview",
        "resident-interview",
        "chair-interview"
      ]
    },
    {
      "question": "Tell me something about yourself that is not on your application.",
      "types": [
        "pd-interview",
        "resident-interview"
      ]
    },
    {
      "question": "What do you do outside medicine?",
      "types": [
        "resident-interview"
      ]
    },
    {
      "question": "Tell me more about a hobby on your application.",
      "types": [
        "resident-interview"
      ]
    },
    {
      "question": "What are your core values?",
      "types": [
        "resident-interview",
        "faculty-interview"
      ]
    },
    {
      "question": "Who is a mentor or role model of yours, and why?",
      "types": [
        "resident-interview"
      ]
    },
    {
      "question": "What were you like as a child?",
      "types": [
        "resident-interview"
      ]
    },
    {
      "question": "What is one thing your family finds irritating about you?",
      "types": [
        "pd-interview",
        "resident-interview"
      ]
    },
    {
      "question": "What is your worst fear?",
      "types": [
        "resident-interview"
      ]
    },
    {
      "question": "What irritates you about other people, and how do you deal with it?",
      "types": [
        "resident-interview",
        "faculty-interview"
      ]
    },
    {
      "question": "Tell me something exciting about yourself.",
      "types": [
        "resident-interview"
      ]
    },
    {
      "question": "Tell me about your most recent volunteer work and what you learned from it.",
      "types": [
        "resident-interview",
        "chair-interview"
      ]
    },
    {
      "question": "What experience would you tell your high-school self not to miss?",
      "types": [
        "resident-interview"
      ]
    },
    {
      "question": "If you were interviewing yourself, what is the most important question you would ask?",
      "types": [
        "pd-interview",
        "resident-interview"
      ]
    },
    {
      "question": "If you were an animal, what would you be and why?",
      "types": [
        "resident-interview"
      ]
    },
    {
      "question": "If you could be any superhero or villain, who would you be?",
      "types": [
        "resident-interview"
      ]
    },
    {
      "question": "Tell me a joke.",
      "types": [
        "resident-interview"
      ]
    },
    {
      "question": "If you could meet any famous person, living or dead, who would it be and why?",
      "types": [
        "resident-interview"
      ]
    },
    {
      "question": "If you could change one event in history, what would it be?",
      "types": [
        "resident-interview"
      ]
    },
    {
      "question": "If you were given a million dollars, what would you do with it?",
      "types": [
        "resident-interview"
      ]
    },
    {
      "question": "If your house were on fire, which three things would you save?",
      "types": [
        "resident-interview"
      ]
    },
    {
      "question": "If a genie granted you three wishes, what would they be?",
      "types": [
        "resident-interview"
      ]
    },
    {
      "question": "If your life were a book, what would the title be?",
      "types": [
        "resident-interview"
      ]
    },
    {
      "question": "The residents are making a playlist. What song would you add?",
      "types": [
        "resident-interview"
      ]
    },
    {
      "question": "If you got a tattoo, what would it be?",
      "types": [
        "resident-interview"
      ]
    },
    {
      "question": "Would you live on Mars if you could?",
      "types": [
        "resident-interview"
      ]
    },
    {
      "question": "Name two fictional characters you relate to.",
      "types": [
        "resident-interview"
      ]
    },
    {
      "question": "If you could keep only one app on your phone, which would it be?",
      "types": [
        "resident-interview"
      ]
    },
    {
      "question": "What is your Myers-Briggs type?",
      "types": [
        "resident-interview"
      ]
    },
    {
      "question": "On a scale from 'dumb' to 'lazy', where are you?",
      "types": [
        "resident-interview"
      ]
    },
    {
      "question": "Pick a topic and argue both sides without telling me which side you support.",
      "types": [
        "resident-interview",
        "faculty-interview"
      ]
    }
  ],
  "interview_types": [
    {
      "title": "Residency: core interview",
      "types": [
        "pd-interview"
      ]
    },
    {
      "title": "Residency: ethics and situational scenarios",
      "types": [
        "faculty-interview"
      ]
    },
    {
      "title": "Residency: program director deep-dive",
      "types": [
        "pd-interview"
      ]
    },
    {
      "title": "Residency for international medical graduates",
      "types": [
        "pd-interview"
      ]
    },
    {
      "title": "Internal Medicine residency",
      "types": [
        "pd-interview"
      ]
    },
    {
      "title": "Family Medicine residency",
      "types": [
        "pd-interview"
      ]
    },
    {
      "title": "Pediatrics residency",
      "types": [
        "pd-interview"
      ]
    },
    {
      "title": "Psychiatry residency",
      "types": [
        "pd-interview"
      ]
    },
    {
      "title": "IMG residency: motivation and fit",
      "types": [
        "pd-interview"
      ]
    },
    {
      "title": "IMG residency: your path",
      "types": [
        "pd-interview"
      ]
    },
    {
      "title": "IMG residency: behavioural",
      "types": [
        "pd-interview"
      ]
    },
    {
      "title": "IMG residency: patients and teams",
      "types": [
        "pd-interview"
      ]
    },
    {
      "title": "IMG residency: ethics and professionalism",
      "types": [
        "pd-interview"
      ]
    },
    {
      "title": "IMG residency: the program director's rapid round",
      "types": [
        "pd-interview"
      ]
    }
  ],
  "interviews": [
    {
      "title": "IMG Residency Template: PD interview",
      "interviewer_persona": "Dr. Anita Kapoor, program director of a community residency program that trains many international medical graduates. Friendly and curious; wants to know why this specialty and this kind of program, and listens for specifics.",
      "tags": [
        "residency",
        "img",
        "img-residency-template",
        "pd-interview"
      ],
      "questions": [
        "Walk me through your journey up to this point.",
        "Why did you choose this specialty?",
        "Why our program, and what would you bring to it?",
        "What are your red flags?",
        "Have you taken Step 3, and if not, what is your plan?",
        "What questions do you have for us?"
      ]
    },
    {
      "title": "IMG Residency Template: resident interview",
      "interviewer_persona": "Dr. Samuel Okoye, a second-year resident in Dr. Anita Kapoor's community residency program, which trains many international medical graduates; trained abroad before residency. Relaxed and conversational; asks about life outside work, how you fit in a team, and why you want to train here.",
      "tags": [
        "residency",
        "img",
        "img-residency-template",
        "resident-interview"
      ],
      "questions": [
        "What do you do outside medicine?",
        "What do you know about this city, and what are you looking forward to about living here?",
        "What kind of colleagues are you looking for?",
        "Do you prefer working in a team or on your own?",
        "What challenges do you expect in balancing your professional and personal life?",
        "The residents are making a playlist. What song would you add?"
      ]
    },
    {
      "title": "IMG Residency Template: faculty interview",
      "interviewer_persona": "Dr. Laura Chen, an attending physician and core faculty member in Dr. Anita Kapoor's community residency program, who supervises residents on the wards. Curious and precise; asks for clinical stories, how you teach and learn, and how you handle hard calls.",
      "tags": [
        "residency",
        "img",
        "img-residency-template",
        "faculty-interview"
      ],
      "questions": [
        "Tell me about an interesting case and what you learned from it.",
        "Present a recent patient to me as you would on rounds.",
        "Your attending asks you a question and you aren't sure of the answer. What do you do?",
        "What is your approach to teaching, and what makes a good teacher?",
        "Would you describe yourself as a lifelong learner?",
        "Describe a situation where your personal ethics were challenged."
      ]
    },
    {
      "title": "IMG Residency Template: chair interview",
      "interviewer_persona": "Dr. Robert Hayes, chair of the department of medicine at the academically affiliated hospital that runs Dr. Anita Kapoor's community residency program. Thoughtful and big-picture; asks about your vision, leadership, career plans and where healthcare is heading.",
      "tags": [
        "residency",
        "img",
        "img-residency-template",
        "chair-interview"
      ],
      "questions": [
        "How do you see the delivery of healthcare changing over the next ten years?",
        "What will you do differently when you become an attending?",
        "Tell me about a time you led a team.",
        "Are you interested in academic medicine or clinical practice?",
        "What kind of legacy do you want to leave?",
        "What is the most pressing issue in healthcare today, and what would you do about it?"
      ]
    }
  ],
  "ask_questions": [
    {
      "text": "Would you choose this program again if you were applying now?",
      "who": [
        "resident-interview"
      ]
    },
    {
      "text": "How is continuity clinic structured, and are residents pulled to it while on the wards?",
      "who": [
        "pd-interview",
        "resident-interview"
      ]
    },
    {
      "text": "Where do your graduates go after residency: fellowship, academic medicine or practice?",
      "who": [
        "pd-interview",
        "resident-interview",
        "faculty-interview"
      ]
    },
    {
      "text": "What is the program's accreditation status, and if there were citations at the last review, what has been done about them?",
      "who": [
        "pd-interview"
      ]
    },
    {
      "text": "What unique opportunities does your program offer?",
      "who": [
        "pd-interview",
        "resident-interview"
      ]
    },
    {
      "text": "What types of cases does the program struggle to get exposure to?",
      "who": [
        "resident-interview"
      ]
    },
    {
      "text": "How is supervision structured, and is the balance between independence and supervision right?",
      "who": [
        "pd-interview",
        "resident-interview"
      ]
    },
    {
      "text": "How much non-educational work do residents do, and is there enough ancillary support such as phlebotomy, respiratory therapy and social work?",
      "who": [
        "pd-interview",
        "resident-interview",
        "faculty-interview"
      ]
    },
    {
      "text": "What teaching responsibilities do residents have with medical students, and is that time protected?",
      "who": [
        "pd-interview",
        "resident-interview"
      ]
    },
    {
      "text": "What support is there for residents who need academic help?",
      "who": [
        "pd-interview",
        "resident-interview"
      ]
    },
    {
      "text": "What qualities help a resident excel in this program?",
      "who": [
        "pd-interview",
        "faculty-interview"
      ]
    },
    {
      "text": "How are back-up call and sick-call coverage handled?",
      "who": [
        "resident-interview"
      ]
    },
    {
      "text": "What does the didactic curriculum look like: lectures, journal clubs, grand rounds, board review?",
      "who": [
        "pd-interview",
        "resident-interview"
      ]
    },
    {
      "text": "How much of the time is inpatient and how much outpatient, and is that balance right?",
      "who": [
        "resident-interview"
      ]
    },
    {
      "text": "What share of residents complete the program and pass the boards on the first attempt?",
      "who": [
        "pd-interview"
      ]
    },
    {
      "text": "How and how often are residents evaluated, and what other feedback do they get, such as the in-training exam?",
      "who": [
        "pd-interview",
        "resident-interview",
        "faculty-interview"
      ]
    },
    {
      "text": "What made you choose this program?",
      "who": [
        "resident-interview"
      ]
    },
    {
      "text": "What kind of person is happiest in this program?",
      "who": [
        "pd-interview",
        "resident-interview"
      ]
    },
    {
      "text": "What is the typical patient load, and are there caps?",
      "who": [
        "pd-interview",
        "resident-interview"
      ]
    },
    {
      "text": "What is the parental leave policy, and how have residents taking it been supported?",
      "who": [
        "resident-interview"
      ]
    },
    {
      "text": "What is your favourite thing about working here?",
      "who": [
        "resident-interview"
      ]
    },
    {
      "text": "What is the hardest part of residency here?",
      "who": [
        "resident-interview"
      ]
    },
    {
      "text": "What is the call schedule like?",
      "who": [
        "resident-interview"
      ]
    },
    {
      "text": "What has changed since you joined the program?",
      "who": [
        "resident-interview"
      ]
    },
    {
      "text": "What have been your favourite and least favourite rotations?",
      "who": [
        "resident-interview"
      ]
    },
    {
      "text": "What do you see as the program's greatest strengths, and where could it improve?",
      "who": [
        "pd-interview",
        "resident-interview",
        "faculty-interview"
      ]
    },
    {
      "text": "What do you like best about this city or area?",
      "who": [
        "resident-interview"
      ]
    },
    {
      "text": "What are your expectations of residents?",
      "who": [
        "pd-interview"
      ]
    },
    {
      "text": "Are residents allowed to moonlight, and what are the rules?",
      "who": [
        "pd-interview",
        "resident-interview"
      ]
    },
    {
      "text": "What rotations are required in the first year and in later years?",
      "who": [
        "pd-interview"
      ]
    },
    {
      "text": "What is the patient mix, and what are the community's demographics?",
      "who": [
        "pd-interview",
        "resident-interview",
        "faculty-interview"
      ]
    },
    {
      "text": "What informal learning opportunities are there, such as bedside teaching?",
      "who": [
        "pd-interview",
        "resident-interview"
      ]
    },
    {
      "text": "What are the basic resident benefits?",
      "who": [
        "pd-interview",
        "resident-interview"
      ]
    },
    {
      "text": "How does the program take residents' feedback, and what has it changed because of it?",
      "who": [
        "pd-interview",
        "resident-interview"
      ]
    },
    {
      "text": "What do you do outside work?",
      "who": [
        "resident-interview"
      ]
    },
    {
      "text": "What research opportunities are there for residents, is research required, and is there protected time for it?",
      "who": [
        "pd-interview",
        "resident-interview"
      ]
    },
    {
      "text": "Is there funding for books, courses and conference travel?",
      "who": [
        "pd-interview",
        "resident-interview"
      ]
    },
    {
      "text": "Is there formal training for residents on teaching and giving feedback?",
      "who": [
        "pd-interview",
        "resident-interview"
      ]
    },
    {
      "text": "What does orientation look like for incoming residents?",
      "who": [
        "pd-interview",
        "resident-interview",
        "faculty-interview"
      ]
    },
    {
      "text": "Is the balance between service and education right?",
      "who": [
        "resident-interview"
      ]
    },
    {
      "text": "Is there a union or a house officers' association, and is membership required?",
      "who": [
        "pd-interview",
        "resident-interview"
      ]
    },
    {
      "text": "Is there a formal mentoring program, and do faculty serve as mentors?",
      "who": [
        "pd-interview",
        "resident-interview"
      ]
    },
    {
      "text": "How approachable and available are the faculty and attendings?",
      "who": [
        "resident-interview"
      ]
    },
    {
      "text": "How do residents get to work, and is parking a problem or a cost?",
      "who": [
        "resident-interview"
      ]
    },
    {
      "text": "How many internal candidates do your fellowships take, and do residents usually need an extra chief year first?",
      "who": [
        "pd-interview",
        "resident-interview"
      ]
    },
    {
      "text": "When your trainees move on, what are they known for?",
      "who": [
        "pd-interview",
        "faculty-interview"
      ]
    },
    {
      "text": "I heard about [something from the tour or presentation]. Can you tell me more about it?",
      "who": [
        "pd-interview"
      ]
    },
    {
      "text": "How financially stable is the sponsoring institution?",
      "who": [
        "pd-interview"
      ]
    },
    {
      "text": "How do residents with partners or children find life in the program and the area?",
      "who": [
        "resident-interview"
      ]
    },
    {
      "text": "How many hours do residents work, and how often do they reach the duty-hour limits?",
      "who": [
        "resident-interview"
      ]
    },
    {
      "text": "How has the program changed in recent years, and are changes to its size or structure planned?",
      "who": [
        "pd-interview"
      ]
    },
    {
      "text": "How does the program support residents after a mistake, a tough case or a bad outcome?",
      "who": [
        "pd-interview",
        "resident-interview",
        "faculty-interview"
      ]
    },
    {
      "text": "How does the program support residents applying for fellowship?",
      "who": [
        "pd-interview",
        "resident-interview"
      ]
    },
    {
      "text": "How does the workload here compare with other programs?",
      "who": [
        "resident-interview"
      ]
    },
    {
      "text": "How does residents' autonomy grow through the program?",
      "who": [
        "pd-interview",
        "resident-interview"
      ]
    },
    {
      "text": "How do residents get along with each other, and with residents in other programs?",
      "who": [
        "resident-interview"
      ]
    },
    {
      "text": "How committed is the institution to graduate medical education, and how does that show?",
      "who": [
        "pd-interview"
      ]
    },
    {
      "text": "How are residents represented at the institution level?",
      "who": [
        "pd-interview",
        "resident-interview"
      ]
    },
    {
      "text": "Does the hospital offer fertility benefits?",
      "who": [
        "pd-interview",
        "resident-interview"
      ]
    },
    {
      "text": "Can you tell me about your day-to-day routine?",
      "who": [
        "resident-interview"
      ]
    },
    {
      "text": "Are away rotations possible?",
      "who": [
        "pd-interview"
      ]
    },
    {
      "text": "Are any required rotations outside the city?",
      "who": [
        "pd-interview"
      ]
    },
    {
      "text": "Are there wellness events, and are any mandatory?",
      "who": [
        "resident-interview"
      ]
    },
    {
      "text": "Are meals provided on call?",
      "who": [
        "resident-interview"
      ]
    },
    {
      "text": "What is your philosophy on research during residency?",
      "who": [
        "pd-interview",
        "chair-interview"
      ]
    },
    {
      "text": "Do you believe research is essential to becoming a strong clinician?",
      "who": [
        "pd-interview",
        "chair-interview"
      ]
    }
  ]
}$types$;
  v_rubric uuid;
  v_bad int;
begin
  select r.id into v_rubric
  from public.rubrics r
  where r.owner_id is null and r.data->>'title' = doc->>'rubric_title'
  order by r.created_at, r.id
  limit 1;
  if v_rubric is null then
    raise exception 'AMI-64: starter rubric % not found; apply 0006 first', doc->>'rubric_title';
  end if;
  select count(*) into v_bad
  from jsonb_array_elements(doc->'question_types') as s(value)
  where not exists (select 1 from public.questions q
                    where q.owner_id is null and q.question = s.value->>'question');
  select v_bad + count(*) into v_bad
  from jsonb_array_elements(doc->'interview_types') as s(value)
  where not exists (select 1 from public.interviews i
                    where i.owner_id is null and i.title = s.value->>'title');
  if v_bad > 0 then
    raise exception 'AMI-64: % residency starter(s) not found; apply 0006 and 0007 first', v_bad;
  end if;

  -- 1. Interview-type tags on the residency starter questions, appended when missing.
  update public.questions q
  set tags = q.tags || array(
    select t from jsonb_array_elements_text(s.value->'types') with ordinality as u(t, n)
    where not t = any (q.tags)
    order by u.n
  )
  from jsonb_array_elements(doc->'question_types') as s(value)
  where q.owner_id is null and q.question = s.value->>'question'
    and exists (
      select 1 from jsonb_array_elements_text(s.value->'types') as t(v) where not t.v = any (q.tags)
    );

  -- 2. ... and on the residency starter interviews.
  update public.interviews i
  set tags = i.tags || array(
    select t from jsonb_array_elements_text(s.value->'types') with ordinality as u(t, n)
    where not t = any (i.tags)
    order by u.n
  )
  from jsonb_array_elements(doc->'interview_types') as s(value)
  where i.owner_id is null and i.title = s.value->>'title'
    and exists (
      select 1 from jsonb_array_elements_text(s.value->'types') as t(v) where not t.v = any (i.tags)
    );

  -- 3. The template's four interviews, by title, on the rubric, dated before every existing
  --    starter and one second apart, so newest-first lists show them together and in order.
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

  -- 4. The questions to ask, in the document's order.
  insert into public.ask_questions (text, who)
  select a.value->>'text',
         array(select e from jsonb_array_elements_text(a.value->'who') with ordinality as t(e, n)
               order by t.n)
  from jsonb_array_elements(doc->'ask_questions') with ordinality as a(value, ordinality)
  order by a.ordinality
  on conflict (text) do nothing;

  -- 5. Everything matches the document; otherwise roll it all back.
  select count(*) into v_bad
  from jsonb_array_elements(doc->'question_types') as s(value)
  where not exists (
    select 1 from public.questions q
    where q.owner_id is null and q.question = s.value->>'question'
      and array(select jsonb_array_elements_text(s.value->'types')) <@ q.tags
  );
  select v_bad + count(*) into v_bad
  from jsonb_array_elements(doc->'interview_types') as s(value)
  where not exists (
    select 1 from public.interviews i
    where i.owner_id is null and i.title = s.value->>'title'
      and array(select jsonb_array_elements_text(s.value->'types')) <@ i.tags
  );
  select v_bad + count(*) into v_bad
  from jsonb_array_elements(doc->'interviews') with ordinality as i(value, ordinality)
  cross join lateral jsonb_array_elements(i.value->'questions') with ordinality as q(value, ordinality)
  where not exists (
    select 1
    from public.interview_items it
    join public.interviews x on x.id = it.interview_id
    join public.questions y on y.id = it.question_id
    where x.owner_id is null and x.title = i.value->>'title' and it.position = q.ordinality
      and y.question = q.value #>> '{}'
  );
  select v_bad + count(*) into v_bad
  from jsonb_array_elements(doc->'ask_questions') as a(value)
  where not exists (
    select 1 from public.ask_questions x
    where x.text = a.value->>'text'
      and x.who = array(select jsonb_array_elements_text(a.value->'who'))
  );
  -- every residency starter question and interview has a type; the general ones have none
  select v_bad + count(*) into v_bad
  from public.questions q
  where q.owner_id is null and 'residency' = any (q.tags)
    and not q.tags && array['pd-interview', 'resident-interview', 'faculty-interview',
                            'chair-interview'];
  select v_bad + count(*) into v_bad
  from public.questions q
  where q.owner_id is null and not 'residency' = any (q.tags)
    and q.tags && array['pd-interview', 'resident-interview', 'faculty-interview',
                        'chair-interview'];
  if v_bad > 0
     or exists (
       select 1
       from jsonb_array_elements(doc->'interviews') as i(value)
       join public.interviews x on x.owner_id is null and x.title = i.value->>'title'
       where (select count(*) from public.interview_items it where it.interview_id = x.id)
             <> jsonb_array_length(i.value->'questions')
     ) then
    raise exception 'AMI-64 interview types incomplete: % mismatch(es)', v_bad;
  end if;
end
$migration$;
