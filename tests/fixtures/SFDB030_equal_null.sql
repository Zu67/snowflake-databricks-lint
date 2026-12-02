SELECT * FROM src s JOIN tgt t ON EQUAL_NULL(s.email, t.email);
