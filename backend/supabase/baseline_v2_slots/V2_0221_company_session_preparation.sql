alter table app.dpp_session_revisions add column company_preparation_question text
    constraint company_session_preparation_question_valid check (
        company_preparation_question is null or
        (mode = 'aveli_ab' and char_length(btrim(company_preparation_question)) between 1 and 280)
    );
alter table app.company_session_contacts add column preparation_answer text
    constraint company_session_preparation_answer_valid check (
        preparation_answer is null or char_length(btrim(preparation_answer)) between 1 and 1000
    );
