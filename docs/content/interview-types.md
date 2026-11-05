# Interview types and questions to ask (AMI-64, 2026-11-05)

A residency interview day has separate interviews: with the program director, with residents, with faculty and sometimes with the chair. The owner asked for the residency question bank and the interviews to be organised by that type. Migration 0008 adds four interview-type tags to the residency starters. It changes no question text or key points. It adds the IMG Residency Template, four interviews that make one interview day, and a separate read-only list of questions the candidate can ask.

## The interview types

| Tag | Interview with | Sheet "Who" value |
|---|---|---|
| `pd-interview` | the program director or an associate program director | PD |
| `resident-interview` | residents, including the pre-interview social | Residents |
| `faculty-interview` | faculty and attendings, including scenario stations | Faculty |
| `chair-interview` | the department chair | Chair |

## How the starter questions are classified

The sheet gives a "Who" only for the questions to ask, so the classification of interview questions is ours. The rule has two parts:

1. **By theme.** Each of a question's theme tags maps to the interviews that typically ask it:

   | Interview type | Theme tags |
   |---|---|
   | `pd-interview` | `motivation`, `program-fit`, `career-goals`, `path-and-gaps`, `us-experience`, `visa`, `feedback`, `strengths-weaknesses`, `program director` |
   | `resident-interview` | `program-fit`, `stress`, `teamwork`, `personal`, `curveball`, `wellbeing` |
   | `faculty-interview` | `behavioural`, `conflict`, `patient-story`, `communication`, `ethics`, `research-cv`, `teaching`, `professionalism`, `situational`, `research` |
   | `chair-interview` | `career-goals`, `leadership`, `health-policy` |

   `residency`, `img` and the specialty tags (internal medicine, family medicine, pediatrics, psychiatry) map to no type.

2. **By interview.** A question also gets the type of every starter interview it belongs to (below).

A question can therefore have more than one type. The general interview and its 4 questions are not residency starters and get none.

**Counts.** 241 residency starter questions: 44 from 0006 and 197 from 0007. 106 of them have more than one type.

| Type | Questions |
|---|---|
| `pd-interview` | 130 |
| `resident-interview` | 87 |
| `faculty-interview` | 113 |
| `chair-interview` | 28 |

## The starter interviews

Each residency starter interview is tagged by its persona's role.

| Interview | Type | Persona's role |
|---|---|---|
| Residency: core interview | pd-interview | associate program director |
| Residency: ethics and situational scenarios | faculty-interview | faculty interviewer at scenario stations |
| Residency: program director deep-dive | pd-interview | program director |
| Residency for international medical graduates | pd-interview | program director |
| Internal Medicine residency | pd-interview | internal medicine program director |
| Family Medicine residency | pd-interview | family medicine program director |
| Pediatrics residency | pd-interview | pediatrics program director |
| Psychiatry residency | pd-interview | psychiatry program director |
| IMG residency: motivation and fit | pd-interview | program director (Dr. Anita Kapoor) |
| IMG residency: your path | pd-interview | program director (Dr. Anita Kapoor) |
| IMG residency: behavioural | pd-interview | program director (Dr. Anita Kapoor) |
| IMG residency: patients and teams | pd-interview | program director (Dr. Anita Kapoor) |
| IMG residency: ethics and professionalism | pd-interview | program director (Dr. Anita Kapoor) |
| IMG residency: the program director's rapid round | pd-interview | program director (Dr. Anita Kapoor) |
| IMG Residency Template: PD interview (new, template) | pd-interview | program director (Dr. Anita Kapoor) |
| IMG Residency Template: resident interview (new, template) | resident-interview | second-year resident |
| IMG Residency Template: faculty interview (new, template) | faculty-interview | attending, core faculty |
| IMG Residency Template: chair interview (new, template) | chair-interview | department chair |

## The IMG Residency Template

Four new interviews make one IMG interview day, one per interview type, in this order. All four are at one fictional community program that trains many international medical graduates, and the personas say so. Each has 6 questions from the residency bank, chosen by interview-type tag: every question has that type by its theme tags alone. All four use the "Residency interview" rubric and are tagged `residency`, `img`, `img-residency-template` and their type. They are dated before every other starter, one second apart, so newest-first lists show them together and in this order. The PD interview covers the essentials (journey, why this specialty, why this program, red flags, Step 3 and visa, your questions) and can overlap with the six AMI-62 PD interviews.

### 1. IMG Residency Template: PD interview

- **Tags:** residency, img, img-residency-template, pd-interview
- **Persona:** Dr. Anita Kapoor, program director of a community residency program that trains many international medical graduates. Friendly and curious; wants to know why this specialty and this kind of program, and listens for specifics.

| # | Question |
|---|---|
| 1 | Walk me through your journey up to this point. |
| 2 | Why did you choose this specialty? |
| 3 | Why our program, and what would you bring to it? |
| 4 | What are your red flags? |
| 5 | Have you taken Step 3, and if not, what is your plan? |
| 6 | What questions do you have for us? |

### 2. IMG Residency Template: resident interview

- **Tags:** residency, img, img-residency-template, resident-interview
- **Persona:** Dr. Samuel Okoye, a second-year resident in Dr. Anita Kapoor's community residency program, which trains many international medical graduates; trained abroad before residency. Relaxed and conversational; asks about life outside work, how you fit in a team, and why you want to train here.

| # | Question |
|---|---|
| 1 | What do you do outside medicine? |
| 2 | What do you know about this city, and what are you looking forward to about living here? |
| 3 | What kind of colleagues are you looking for? |
| 4 | Do you prefer working in a team or on your own? |
| 5 | What challenges do you expect in balancing your professional and personal life? |
| 6 | The residents are making a playlist. What song would you add? |

### 3. IMG Residency Template: faculty interview

- **Tags:** residency, img, img-residency-template, faculty-interview
- **Persona:** Dr. Laura Chen, an attending physician and core faculty member in Dr. Anita Kapoor's community residency program, who supervises residents on the wards. Curious and precise; asks for clinical stories, how you teach and learn, and how you handle hard calls.

| # | Question |
|---|---|
| 1 | Tell me about an interesting case and what you learned from it. |
| 2 | Present a recent patient to me as you would on rounds. |
| 3 | Your attending asks you a question and you aren't sure of the answer. What do you do? |
| 4 | What is your approach to teaching, and what makes a good teacher? |
| 5 | Would you describe yourself as a lifelong learner? |
| 6 | Describe a situation where your personal ethics were challenged. |

### 4. IMG Residency Template: chair interview

- **Tags:** residency, img, img-residency-template, chair-interview
- **Persona:** Dr. Robert Hayes, chair of the department of medicine at the academically affiliated hospital that runs Dr. Anita Kapoor's community residency program. Thoughtful and big-picture; asks about your vision, leadership, career plans and where healthcare is heading.

| # | Question |
|---|---|
| 1 | How do you see the delivery of healthcare changing over the next ten years? |
| 2 | What will you do differently when you become an attending? |
| 3 | Tell me about a time you led a team. |
| 4 | Are you interested in academic medicine or clinical practice? |
| 5 | What kind of legacy do you want to leave? |
| 6 | What is the most pressing issue in healthcare today, and what would you do about it? |

## Questions to ask

These are the sheet's columns G and H: 112 questions an applicant can ask, with who to ask. They are the candidate's questions, not interview questions, so they live in their own read-only table, `ask_questions`, and are served by `GET /api/ask-questions`.

- **Normalisation:** wording normalised, typos fixed, and duplicates and near-duplicates merged. 112 items became **66**.
- **Who:** the union of the merged items' "Who" values.
- **Excluded under NRMP rules:** questions about how the program will rank the applicant. None of the 112 asks that, so nothing was excluded.
- **Reworded:** G81 asks a resident how their own partner likes the city. It was merged with G75 ("How many of the residents have children?") into one general question about residents with partners or children.
- **Order:** the sheet's order, by each question's first source item. A source such as G12 is the twelfth question in the sheet's column G.

| # | Question | Who | Source |
|---|---|---|---|
| 1 | Would you choose this program again if you were applying now? | resident-interview | G1 |
| 2 | How is continuity clinic structured, and are residents pulled to it while on the wards? | pd-interview, resident-interview | G2, G28 |
| 3 | Where do your graduates go after residency: fellowship, academic medicine or practice? | pd-interview, resident-interview, faculty-interview | G3, G4 |
| 4 | What is the program's accreditation status, and if there were citations at the last review, what has been done about them? | pd-interview | G5, G29, G30, G68 |
| 5 | What unique opportunities does your program offer? | pd-interview, resident-interview | G6 |
| 6 | What types of cases does the program struggle to get exposure to? | resident-interview | G7 |
| 7 | How is supervision structured, and is the balance between independence and supervision right? | pd-interview, resident-interview | G8, G96 |
| 8 | How much non-educational work do residents do, and is there enough ancillary support such as phlebotomy, respiratory therapy and social work? | pd-interview, resident-interview, faculty-interview | G9, G50, G95, G99 |
| 9 | What teaching responsibilities do residents have with medical students, and is that time protected? | pd-interview, resident-interview | G10, G19, G69, G106 |
| 10 | What support is there for residents who need academic help? | pd-interview, resident-interview | G11 |
| 11 | What qualities help a resident excel in this program? | pd-interview, faculty-interview | G12, G20 |
| 12 | How are back-up call and sick-call coverage handled? | resident-interview | G13 |
| 13 | What does the didactic curriculum look like: lectures, journal clubs, grand rounds, board review? | pd-interview, resident-interview | G14, G59, G102 |
| 14 | How much of the time is inpatient and how much outpatient, and is that balance right? | resident-interview | G15 |
| 15 | What share of residents complete the program and pass the boards on the first attempt? | pd-interview | G16, G17 |
| 16 | How and how often are residents evaluated, and what other feedback do they get, such as the in-training exam? | pd-interview, resident-interview, faculty-interview | G18, G27, G73, G90 |
| 17 | What made you choose this program? | resident-interview | G21, G37 |
| 18 | What kind of person is happiest in this program? | pd-interview, resident-interview | G22 |
| 19 | What is the typical patient load, and are there caps? | pd-interview, resident-interview | G23 |
| 20 | What is the parental leave policy, and how have residents taking it been supported? | resident-interview | G24, G79 |
| 21 | What is your favourite thing about working here? | resident-interview | G25 |
| 22 | What is the hardest part of residency here? | resident-interview | G26 |
| 23 | What is the call schedule like? | resident-interview | G31 |
| 24 | What has changed since you joined the program? | resident-interview | G32, G33 |
| 25 | What have been your favourite and least favourite rotations? | resident-interview | G34 |
| 26 | What do you see as the program's greatest strengths, and where could it improve? | pd-interview, resident-interview, faculty-interview | G35, G39, G51 |
| 27 | What do you like best about this city or area? | resident-interview | G36 |
| 28 | What are your expectations of residents? | pd-interview | G38 |
| 29 | Are residents allowed to moonlight, and what are the rules? | pd-interview, resident-interview | G40, G109 |
| 30 | What rotations are required in the first year and in later years? | pd-interview | G41 |
| 31 | What is the patient mix, and what are the community's demographics? | pd-interview, resident-interview, faculty-interview | G42 |
| 32 | What informal learning opportunities are there, such as bedside teaching? | pd-interview, resident-interview | G43, G45 |
| 33 | What are the basic resident benefits? | pd-interview, resident-interview | G44 |
| 34 | How does the program take residents' feedback, and what has it changed because of it? | pd-interview, resident-interview | G46, G60, G62 |
| 35 | What do you do outside work? | resident-interview | G47, G65 |
| 36 | What research opportunities are there for residents, is research required, and is there protected time for it? | pd-interview, resident-interview | G48, G56, G108 |
| 37 | Is there funding for books, courses and conference travel? | pd-interview, resident-interview | G49, G64 |
| 38 | Is there formal training for residents on teaching and giving feedback? | pd-interview, resident-interview | G52 |
| 39 | What does orientation look like for incoming residents? | pd-interview, resident-interview, faculty-interview | G53, G70, G101 |
| 40 | Is the balance between service and education right? | resident-interview | G54, G94 |
| 41 | Is there a union or a house officers' association, and is membership required? | pd-interview, resident-interview | G55, G57 |
| 42 | Is there a formal mentoring program, and do faculty serve as mentors? | pd-interview, resident-interview | G58 |
| 43 | How approachable and available are the faculty and attendings? | resident-interview | G61, G88, G92 |
| 44 | How do residents get to work, and is parking a problem or a cost? | resident-interview | G63, G74 |
| 45 | How many internal candidates do your fellowships take, and do residents usually need an extra chief year first? | pd-interview, resident-interview | G66, G76 |
| 46 | When your trainees move on, what are they known for? | pd-interview, faculty-interview | G67 |
| 47 | I heard about [something from the tour or presentation]. Can you tell me more about it? | pd-interview | G71 |
| 48 | How financially stable is the sponsoring institution? | pd-interview | G72 |
| 49 | How do residents with partners or children find life in the program and the area? | resident-interview | G75, G81 |
| 50 | How many hours do residents work, and how often do they reach the duty-hour limits? | resident-interview | G77 |
| 51 | How has the program changed in recent years, and are changes to its size or structure planned? | pd-interview | G78, G105 |
| 52 | How does the program support residents after a mistake, a tough case or a bad outcome? | pd-interview, resident-interview, faculty-interview | G80, G97 |
| 53 | How does the program support residents applying for fellowship? | pd-interview, resident-interview | G82, G91 |
| 54 | How does the workload here compare with other programs? | resident-interview | G83 |
| 55 | How does residents' autonomy grow through the program? | pd-interview, resident-interview | G84 |
| 56 | How do residents get along with each other, and with residents in other programs? | resident-interview | G85, G86, G98 |
| 57 | How committed is the institution to graduate medical education, and how does that show? | pd-interview | G87 |
| 58 | How are residents represented at the institution level? | pd-interview, resident-interview | G89 |
| 59 | Does the hospital offer fertility benefits? | pd-interview, resident-interview | G93 |
| 60 | Can you tell me about your day-to-day routine? | resident-interview | G100 |
| 61 | Are away rotations possible? | pd-interview | G103 |
| 62 | Are any required rotations outside the city? | pd-interview | G104 |
| 63 | Are there wellness events, and are any mandatory? | resident-interview | G107 |
| 64 | Are meals provided on call? | resident-interview | G110 |
| 65 | What is your philosophy on research during residency? | pd-interview, chair-interview | G111 |
| 66 | Do you believe research is essential to becoming a strong clinician? | pd-interview, chair-interview | G112 |

## Classification of every residency starter question

| Question | Interview types |
|---|---|
| Tell me about yourself and what brought you to medicine. | pd-interview |
| Tell me about a patient encounter that stayed with you. | pd-interview, faculty-interview |
| Describe a time you disagreed with a team member, for example a nurse or a senior resident. How did you handle it? | pd-interview, resident-interview |
| Tell me about a mistake you made in a clinical setting and what you did about it. | pd-interview, faculty-interview |
| How do you handle stress, and what do you do when you feel overwhelmed? | pd-interview, resident-interview |
| Why should we rank you highly? | pd-interview |
| You notice a fellow resident smells of alcohol at the start of a shift. What do you do? | faculty-interview |
| An adult patient with full decision-making capacity refuses a blood transfusion that you believe could save their life. How do you approach this? | faculty-interview |
| A patient's adult son calls and asks you for his mother's diagnosis. She hasn't said who may receive information. What do you do? | faculty-interview |
| You realise you gave a patient the wrong dose of a medication an hour ago. What do you do? | faculty-interview |
| A senior resident asks you to document an examination you did not perform, to save time. How do you respond? | faculty-interview |
| It is your night on call. Three nurses page you at once: a patient with new chest pain, a request for a sleeping tablet, and a patient whose IV has come out. How do you prioritise? | faculty-interview |
| Walk me through your application, and tell me about anything you would like to explain, such as a gap, a low score or a repeated attempt. | pd-interview |
| Tell me about your research or a scholarly project. What was your specific role? | pd-interview, faculty-interview |
| What is your biggest weakness as a future resident? | pd-interview |
| Where do you see yourself in ten years? | pd-interview |
| Why our program, and what would you bring to it? | pd-interview |
| Tell me about a time you received critical feedback. How did you respond? | pd-interview, faculty-interview |
| Why do you want to train in the United States? | pd-interview |
| Tell me about your US clinical experience. What did you learn about how care differs from what you trained in? | pd-interview |
| What have you been doing since you graduated from medical school? | pd-interview |
| How will you adjust to communicating with patients from backgrounds very different from yours? | pd-interview, faculty-interview |
| A patient tells you they would rather see a doctor who trained in the US. How do you respond? | pd-interview, faculty-interview |
| Will you need visa sponsorship, and where are you in your ECFMG certification? | pd-interview |
| Why internal medicine? | pd-interview |
| Tell me about a patient with several chronic conditions whose care you were involved in. What did you learn? | pd-interview |
| A patient is ready for discharge but you are worried they won't manage at home. What do you do? | pd-interview, faculty-interview |
| Are you interested in a fellowship, hospital medicine or primary care after residency? | pd-interview |
| Tell me about a time you advocated for a patient. | pd-interview, faculty-interview |
| Why family medicine? | pd-interview |
| Tell me about a time you cared for a patient over a period of time. What did continuity add? | pd-interview |
| A patient who smokes says they're not interested in quitting. How do you approach the conversation? | pd-interview, faculty-interview |
| How would you explain a new diagnosis of type 2 diabetes to a patient with limited health literacy? | pd-interview, faculty-interview |
| What draws you to working with underserved communities, and what challenges do you expect? | pd-interview |
| Why pediatrics? | pd-interview |
| A parent is very anxious and frustrated that their child isn't getting better. How do you handle the conversation? | pd-interview, faculty-interview |
| A 15-year-old asks you not to tell their parents something they have shared with you. What do you do? | pd-interview, faculty-interview |
| You notice injuries on a child that don't match the explanation given. What do you do? | pd-interview, faculty-interview |
| Tell me about a time you worked with a child or family from a different background from yours. | pd-interview, faculty-interview |
| Why psychiatry? | pd-interview |
| Tell me about a patient with mental illness whose care affected you. | pd-interview |
| A patient on the ward becomes agitated and starts shouting at staff. How do you respond? | pd-interview, faculty-interview |
| During a routine visit, a patient tells you they have been thinking about ending their life. What do you do? | pd-interview, faculty-interview |
| Psychiatry can be emotionally demanding. How do you look after yourself? | pd-interview, resident-interview |
| Why did you choose this specialty? | pd-interview |
| What have you done to make sure this specialty is right for you? | pd-interview |
| How did lifestyle considerations factor into your choice of specialty? | pd-interview |
| What do you see as the best and the hardest parts of this specialty? | pd-interview |
| What will be the toughest part of this specialty for you personally? | pd-interview |
| Why would you be good in this specialty? | pd-interview |
| What makes an ideal doctor in this specialty? | pd-interview |
| What challenges will this specialty face in the next ten years? | pd-interview, chair-interview |
| What motivates you? | pd-interview, resident-interview |
| What are you passionate about? | pd-interview, resident-interview |
| If you hadn't chosen medicine, what would you be doing? | pd-interview, resident-interview |
| What are you looking for in a residency program? | pd-interview, resident-interview |
| What do you look for in a program director or an attending? | pd-interview, resident-interview, faculty-interview |
| What do you know about this city, and what are you looking forward to about living here? | pd-interview, resident-interview |
| Do you have any ties to this area? | pd-interview, resident-interview |
| How did you learn about this program? | pd-interview, resident-interview |
| What do you think of our mission, and how does your experience fit it? | pd-interview, resident-interview |
| What do you see as the strengths of this program, and what would you change? | pd-interview, resident-interview |
| How would you shape the curriculum here? | pd-interview, resident-interview, faculty-interview |
| What kind of colleagues are you looking for? | pd-interview, resident-interview |
| Why do you want to train at a community or for-profit hospital? | pd-interview, resident-interview |
| What questions do you have for us? | pd-interview, resident-interview |
| We have a minute left. What would you like us to remember about you? | pd-interview, resident-interview |
| Are you interested in academic medicine or clinical practice? | pd-interview, chair-interview |
| What skills do you most want to develop during residency? | pd-interview, chair-interview |
| What kind of legacy do you want to leave? | pd-interview, resident-interview, chair-interview |
| Looking back at the end of your career, what do you think you might regret? | pd-interview, resident-interview, chair-interview |
| How do you see your role as a physician fitting with your role in the community? | pd-interview, chair-interview |
| What will you do differently when you become an attending? | pd-interview, chair-interview |
| Walk me through your journey up to this point. | pd-interview |
| What was a defining moment or turning point in your medical journey? | pd-interview, faculty-interview |
| Tell me about your medical education and why you chose your school. | pd-interview |
| What have you learned about yourself from your previous jobs? | pd-interview |
| How have your past experiences prepared you for the demands of residency? | pd-interview |
| How prepared are you to care for the patients and conditions we see here? | pd-interview |
| Have you taken Step 3, and if not, what is your plan? | pd-interview |
| Do your test scores reflect your abilities? | pd-interview |
| Did you have any academic challenges during medical school? | pd-interview |
| What was the hardest part of medical school for you? | pd-interview |
| If you failed an important exam, what would you do? | pd-interview, resident-interview |
| What will you do if you don't match this year? | pd-interview |
| How do you rank in your class? | pd-interview |
| What rotation are you on now, and what are you learning from it? | pd-interview |
| Tell me about your typical workday. | pd-interview |
| What clinical experience do you have in this specialty? | pd-interview |
| Tell me about your experience with procedures. | pd-interview |
| What experience do you have with electronic health records? | pd-interview |
| What languages do you speak, and how have you used them with patients? | pd-interview, faculty-interview |
| What gaps were there in your medical training, and how have you addressed them? | pd-interview |
| How have you grown since you started medical school? | resident-interview, faculty-interview |
| Tell me about a hardship you have faced outside medicine. | resident-interview, faculty-interview |
| Tell me about a time you showed resilience. | pd-interview, resident-interview, faculty-interview |
| Tell me about a time you failed. | pd-interview, faculty-interview |
| Tell me about a difficult decision you made in the last year. | pd-interview, faculty-interview |
| Tell me about a time something didn't go according to plan. | faculty-interview |
| Tell me about a time you had to think outside the box to solve a problem. | pd-interview, faculty-interview |
| Tell me about a time you made a personal sacrifice for a patient. | faculty-interview |
| What is the greatest sacrifice you have made to get where you are? | resident-interview, faculty-interview |
| Tell me about a time you went above and beyond for a patient. | faculty-interview |
| Tell me about a time you did the right thing when it was hard. | pd-interview, faculty-interview |
| Tell me about a time you misjudged someone and changed your mind. | faculty-interview |
| Tell me about a time you had to overcome your own bias. | faculty-interview |
| Tell me about a time you saw bias affect patient care. | pd-interview, faculty-interview |
| What is the achievement you are most proud of? | resident-interview, faculty-interview |
| Tell me about a time you worked effectively under pressure. | pd-interview, resident-interview, faculty-interview |
| What do you do when your schedule is suddenly interrupted? | resident-interview, faculty-interview |
| Have you always done the best work you are capable of? | pd-interview, faculty-interview |
| Tell me about a time you had to work with someone you didn't get along with. | resident-interview, faculty-interview |
| How would you deal with a co-resident who isn't doing their share of the work? | pd-interview, resident-interview, faculty-interview |
| Tell me about a time you were upset by a colleague's or a faculty member's behaviour. | faculty-interview |
| Tell me about a time you handled conflict as a leader. | faculty-interview, chair-interview |
| Tell me about a time a medical team wasn't working well together. | resident-interview, faculty-interview |
| Tell me about a time you had a difference of opinion and persuaded the other person. | faculty-interview |
| Your senior resident insists on a treatment plan you think could harm the patient. What do you do? | pd-interview, faculty-interview |
| A nurse believes your patient needs something you don't think is indicated. How do you handle it? | pd-interview, resident-interview, faculty-interview |
| Have you had difficulty getting along with supervisors or coworkers? | faculty-interview |
| Tell me about a challenging conversation you witnessed with a patient or between colleagues. | faculty-interview |
| What types of people do you find difficult to work with? | resident-interview, faculty-interview |
| Was there a time on rotations when you didn't feel part of the team? How did you handle it? | resident-interview, faculty-interview |
| What feedback have you heard most often? | pd-interview |
| Tell me about feedback that surprised you. | pd-interview |
| Tell me about an evaluation you disagreed with. | pd-interview |
| What might your last resident or attending want to change about your work habits? | pd-interview |
| What challenges do you expect in balancing your professional and personal life? | resident-interview |
| When are you least efficient or effective? | pd-interview, resident-interview |
| If a patient had a bad outcome, how would it affect you, and how would you cope? | resident-interview, faculty-interview |
| How will you deal with the possibility of being sued? | resident-interview, faculty-interview |
| What are your greatest strengths? | pd-interview |
| What do you think will be your biggest challenge in residency? | pd-interview |
| If you could change one thing about your personality, what would it be? | pd-interview, resident-interview |
| What part of your CV do you most need to improve? | pd-interview, faculty-interview |
| What misconceptions do people have about you? | pd-interview, resident-interview |
| What will make you a good resident? | pd-interview |
| What are your red flags? | pd-interview |
| How would your friends and colleagues describe you? | pd-interview, resident-interview |
| Describe yourself in three words. | pd-interview, resident-interview |
| How would you describe your personality? | pd-interview, resident-interview |
| How would you describe your decision-making style? | pd-interview |
| Describe your emotional approach to patients. | pd-interview, faculty-interview |
| Would you describe yourself as a lifelong learner? | pd-interview, faculty-interview |
| Tell me about your most challenging patient. | pd-interview, faculty-interview |
| How do you deal with an upset or angry patient? | pd-interview, faculty-interview |
| Tell me about a patient encounter where you had to show empathy. | faculty-interview |
| Tell me about an emotionally difficult patient encounter. | resident-interview, faculty-interview |
| Tell me about an interesting case and what you learned from it. | faculty-interview |
| Tell me about a clinical situation that didn't go as well as you would have liked. | faculty-interview |
| Describe a clinical situation you handled well. | faculty-interview |
| Describe a particularly meaningful experience during your medical training. | faculty-interview |
| Tell me about a time in medicine when you didn't like what you saw. | faculty-interview |
| Tell me about a time a patient had cultural or other barriers to shared decision-making. | faculty-interview |
| Tell me about a time you helped a patient through a difficult social situation. | faculty-interview, chair-interview |
| What kinds of patients do you find hardest to relate to, and how do you build rapport with them? | faculty-interview |
| Tell me about a time your medical team showed you compassion. | resident-interview, faculty-interview |
| How do you approach complex patients? | faculty-interview |
| What are your favourite and least favourite chief complaints? | resident-interview, faculty-interview |
| What were your favourite and least favourite rotations? | pd-interview, faculty-interview |
| Tell me about the best teacher or attending you have had. | faculty-interview |
| Which physician qualities do you admire most, and which least? | faculty-interview |
| Present a recent patient to me as you would on rounds. | faculty-interview |
| Walk me through how you would sign out a patient to the night team. | faculty-interview |
| Your attending asks you a question and you aren't sure of the answer. What do you do? | faculty-interview |
| How would you answer a patient's question if you weren't sure of the answer? | faculty-interview |
| How would you break bad news to a family, for example that their child is in a coma? | pd-interview, faculty-interview |
| How would you respond to a patient whose beliefs conflict with the medical evidence? | pd-interview, faculty-interview |
| How would you handle a patient who arrives late for an appointment? | faculty-interview |
| What is your idea of the ideal doctor-patient relationship? | faculty-interview |
| What does the biopsychosocial model mean to you in practice? | faculty-interview |
| Tell me about a time you said something you later regretted. | faculty-interview |
| Tell me about a time you experienced poor communication and how you handled it. | faculty-interview |
| Tell me about a time you had to build rapport quickly with someone. | faculty-interview |
| Tell me about a great team you were part of. What made it work? | pd-interview, resident-interview |
| Do you prefer working in a team or on your own? | resident-interview |
| Tell me about a time you worked well in an interdisciplinary team. | resident-interview |
| Tell me about a time you worked with someone from a very different culture. | resident-interview, faculty-interview |
| Tell me about a nurse or another team member you learned from. | resident-interview |
| Tell me about a time you led a team. | chair-interview |
| What qualities does a good leader need? | chair-interview |
| Tell me about a leader you admire and why. | chair-interview |
| Tell me about a time you had to delegate. | resident-interview, chair-interview |
| Tell me about your experience teaching others. | faculty-interview |
| What is your approach to teaching, and what makes a good teacher? | faculty-interview |
| Teach me something non-medical in a few minutes. | resident-interview, faculty-interview |
| What would you improve about the education at your medical school? | faculty-interview |
| What were your best and worst educational experiences? | faculty-interview |
| What medical books or journals do you read? | faculty-interview |
| What was the last book you read? | resident-interview, faculty-interview |
| What do you think is the most important clinical question in medicine today? | faculty-interview |
| Do you plan to make research part of your career? | pd-interview, faculty-interview, chair-interview |
| If you had an unlimited budget, what research project would you start? | faculty-interview |
| Tell me more about the story in your personal statement. | resident-interview, faculty-interview |
| What does professionalism mean to you? | pd-interview, faculty-interview |
| Describe a situation where your personal ethics were challenged. | faculty-interview |
| Tell me about a clinical case that involved an ethical dilemma. | pd-interview, faculty-interview |
| Do physicians have the right to refuse care to patients because of their insurance? | pd-interview, faculty-interview, chair-interview |
| Tell me about a time you were caught being untruthful and how you handled it. | faculty-interview |
| What does health equity mean to you, and what are the barriers to it here? | chair-interview |
| How do social determinants of health affect your patients? | faculty-interview, chair-interview |
| What is the most pressing issue in healthcare today, and what would you do about it? | chair-interview |
| How do you see the delivery of healthcare changing over the next ten years? | chair-interview |
| How would you improve access to healthcare in this country? | chair-interview |
| What is your view on single-payer or socialised healthcare? | chair-interview |
| What do you think about the legalisation of marijuana? | chair-interview |
| What do you think about residents forming unions? | chair-interview |
| What is your view on diversity, equity and inclusion in medicine? | chair-interview |
| How will you contribute to diversity and cultural understanding in our program? | faculty-interview, chair-interview |
| What issue matters most to you, and what have you done about it? | resident-interview, chair-interview |
| How much of a resident's success depends on the resident, and how much on the program? | pd-interview, resident-interview, chair-interview |
| Tell me something about yourself that is not on your application. | pd-interview, resident-interview |
| What do you do outside medicine? | resident-interview |
| Tell me more about a hobby on your application. | resident-interview |
| What are your core values? | resident-interview, faculty-interview |
| Who is a mentor or role model of yours, and why? | resident-interview |
| What were you like as a child? | resident-interview |
| What is one thing your family finds irritating about you? | pd-interview, resident-interview |
| What is your worst fear? | resident-interview |
| What irritates you about other people, and how do you deal with it? | resident-interview, faculty-interview |
| Tell me something exciting about yourself. | resident-interview |
| Tell me about your most recent volunteer work and what you learned from it. | resident-interview, chair-interview |
| What experience would you tell your high-school self not to miss? | resident-interview |
| If you were interviewing yourself, what is the most important question you would ask? | pd-interview, resident-interview |
| If you were an animal, what would you be and why? | resident-interview |
| If you could be any superhero or villain, who would you be? | resident-interview |
| Tell me a joke. | resident-interview |
| If you could meet any famous person, living or dead, who would it be and why? | resident-interview |
| If you could change one event in history, what would it be? | resident-interview |
| If you were given a million dollars, what would you do with it? | resident-interview |
| If your house were on fire, which three things would you save? | resident-interview |
| If a genie granted you three wishes, what would they be? | resident-interview |
| If your life were a book, what would the title be? | resident-interview |
| The residents are making a playlist. What song would you add? | resident-interview |
| If you got a tattoo, what would it be? | resident-interview |
| Would you live on Mars if you could? | resident-interview |
| Name two fictional characters you relate to. | resident-interview |
| If you could keep only one app on your phone, which would it be? | resident-interview |
| What is your Myers-Briggs type? | resident-interview |
| On a scale from 'dumb' to 'lazy', where are you? | resident-interview |
| Pick a topic and argue both sides without telling me which side you support. | resident-interview, faculty-interview |
