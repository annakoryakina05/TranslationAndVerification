-- SQLite 3.50.4. Основа: схема задачи 8 «Научная конференция».
PRAGMA foreign_keys = ON;
DROP TABLE IF EXISTS articles;
DROP TABLE IF EXISTS sections;
DROP TABLE IF EXISTS participants;

CREATE TABLE participants (
    participant_id INTEGER PRIMARY KEY,
    full_name VARCHAR(150) NOT NULL,
    organization VARCHAR(200),
    email VARCHAR(254) NOT NULL UNIQUE
);
CREATE TABLE sections (
    section_id INTEGER PRIMARY KEY,
    conference_id INTEGER NOT NULL,
    name VARCHAR(150) NOT NULL,
    chair_id INTEGER NOT NULL REFERENCES participants(participant_id),
    UNIQUE (conference_id, name)
);
CREATE TABLE articles (
    article_id INTEGER PRIMARY KEY,
    title VARCHAR(300) NOT NULL,
    page_count INTEGER NOT NULL CHECK (page_count > 0),
    submitter_id INTEGER NOT NULL REFERENCES participants(participant_id),
    section_id INTEGER NOT NULL REFERENCES sections(section_id),
    proceedings_id INTEGER,
    proceedings_page INTEGER CHECK (proceedings_page > 0),
    CHECK ((proceedings_id IS NULL AND proceedings_page IS NULL)
        OR (proceedings_id IS NOT NULL AND proceedings_page IS NOT NULL))
);

INSERT INTO participants VALUES
    (1, 'Иванов Алексей Петрович', 'МГУ', 'ivanov@example.org'),
    (2, 'Смирнова Елена Викторовна', 'СПбГУ', 'smirnova@example.org');
INSERT INTO sections VALUES (1, 1, 'Базы данных', 1);
INSERT INTO articles (article_id, title, page_count, submitter_id, section_id)
VALUES (1, 'Исходная корректная статья', 8, 1, 1);

-- Тип: обычная таблица SQLite с INTEGER affinity принимает такой текст.
INSERT INTO articles (article_id, title, page_count, submitter_id, section_id)
VALUES (2, 'Неверный тип', 'не число', 1, 1);
-- NOT NULL.
INSERT INTO articles (article_id, title, page_count, submitter_id, section_id)
VALUES (3, NULL, 8, 1, 1);
-- CHECK (page_count > 0).
INSERT INTO articles (article_id, title, page_count, submitter_id, section_id)
VALUES (4, 'Нарушен CHECK', -1, 1, 1);
-- PRIMARY KEY (article_id).
INSERT INTO articles (article_id, title, page_count, submitter_id, section_id)
VALUES (1, 'Повтор ключа', 8, 1, 1);
-- UNIQUE (participants.email).
INSERT INTO participants VALUES (3, 'Другой участник', NULL, 'ivanov@example.org');
-- FOREIGN KEY (articles.submitter_id -> participants.participant_id).
INSERT INTO articles (article_id, title, page_count, submitter_id, section_id)
VALUES (5, 'Нет автора', 8, 999, 1);

SELECT article_id, page_count, typeof(page_count) AS stored_type
FROM articles WHERE article_id = 2;
