-- Crimnections: every table and every puzzle lives in this file.
-- db.init_db() runs it each time the app starts, so it's safe to run twice, and
-- edits here (a fixed typo, a new puzzle) take effect on the next restart.
--
-- A puzzle is 16 words in four groups of four. Each group has a difficulty level
-- from 1 (Freshman, the most obvious link) to 4 (Senior, the sneakiest).
-- Puzzles are played in id order, one per day starting from START_DATE in
-- crimnections.py; after the last one it starts again at 1.
--
-- To add a puzzle: copy a block at the bottom, give it the next id, and keep
-- all 16 words different. tests/test_crimnections.py checks the rules.

-- ---------------------------------------------------------------- tables

-- The four difficulty levels. emoji is what the share grid uses for that level.
CREATE TABLE IF NOT EXISTS crimnections_levels (
    level   INTEGER PRIMARY KEY CHECK (level BETWEEN 1 AND 4),
    name    TEXT NOT NULL,
    blurb   TEXT NOT NULL,
    emoji   TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS crimnections_puzzles (
    id      INTEGER PRIMARY KEY,
    title   TEXT NOT NULL              -- a nickname for the puzzle, shown under the board
);

-- One row per group: four rows (levels 1-4) per puzzle.
CREATE TABLE IF NOT EXISTS crimnections_groups (
    puzzle_id INTEGER NOT NULL REFERENCES crimnections_puzzles(id),
    level     INTEGER NOT NULL REFERENCES crimnections_levels(level),
    category  TEXT NOT NULL,           -- what the four words have in common
    word1     TEXT NOT NULL,
    word2     TEXT NOT NULL,
    word3     TEXT NOT NULL,
    word4     TEXT NOT NULL,
    PRIMARY KEY (puzzle_id, level)
);

-- ---------------------------------------------------------------- levels

INSERT OR REPLACE INTO crimnections_levels (level, name, blurb, emoji) VALUES
    (1, 'Freshman',  'The most obvious',       '🟨'),
    (2, 'Sophomore', 'A bit trickier',         '🟩'),
    (3, 'Junior',    'Know your campus',       '🟦'),
    (4, 'Senior',    'The sneakiest',          '🟥');

-- ---------------------------------------------------------------- puzzles

INSERT OR REPLACE INTO crimnections_puzzles (id, title) VALUES
    (1,  'Opening Day'),
    (2,  'Press Pass'),
    (3,  'Founding Fathers'),
    (4,  'Hall Pass'),
    (5,  'Red Line'),
    (6,  'Presidential Material'),
    (7,  'Down the Road'),
    (8,  'Commencement'),
    (9,  'Across the River'),
    (10, 'The Game');

INSERT OR REPLACE INTO crimnections_groups (puzzle_id, level, category, word1, word2, word3, word4) VALUES
    -- 1. Opening Day
    (1, 1, 'Harvard libraries',                 'WIDENER',  'LAMONT',   'HOUGHTON',  'PUSEY'),
    (1, 2, 'Ivy League mascots',                'BULLDOG',  'TIGER',    'LION',      'BEAR'),
    (1, 3, 'Rowing words',                      'OAR',      'ERG',      'SCULL',     'SHELL'),
    (1, 4, 'Cambridge ___ Square',              'CENTRAL',  'PORTER',   'INMAN',     'KENDALL'),

    -- 2. Press Pass
    (2, 1, 'First-year dorms in the Yard',      'WELD',     'GRAYS',    'THAYER',    'HOLLIS'),
    (2, 2, 'Harvard student publications',      'CRIMSON',  'LAMPOON',  'ADVOCATE',  'INDEPENDENT'),
    (2, 3, 'U.S. presidents with Harvard degrees', 'KENNEDY', 'OBAMA',  'ROOSEVELT', 'HAYES'),
    (2, 4, 'Finish the tradition: Hasty ___, Primal ___, Housing ___, Head of the ___',
                                                'PUDDING',  'SCREAM',   'DAY',       'CHARLES'),

    -- 3. Founding Fathers
    (3, 1, 'Harvard schools, abbreviated',      'HBS',      'HLS',      'HKS',       'GSD'),
    (3, 2, 'Writers who studied at Harvard',    'EMERSON',  'THOREAU',  'UPDIKE',    'CUMMINGS'),
    (3, 3, 'Houses named for Harvard presidents', 'DUNSTER', 'QUINCY',  'KIRKLAND',  'LEVERETT'),
    (3, 4, 'Final clubs that are also animals', 'FOX',      'OWL',      'FLY',       'BEE'),

    -- 4. Hall Pass
    (4, 1, 'Harvard museums',                   'FOGG',     'PEABODY',  'SACKLER',   'BUSCH-REISINGER'),
    (4, 2, 'Rowing terms',                      'COXSWAIN', 'STROKE',   'BOW',       'CATCH'),
    (4, 3, 'Harvard athletic venues',           'BRIGHT-LANDRY', 'LAVIETES', 'BLODGETT', 'DILLON'),
    (4, 4, '___ Hall, in Harvard Yard',         'SEVER',    'EMERSON',  'BOYLSTON',  'ROBINSON'),

    -- 5. Red Line
    (5, 1, 'Red Line stops',                    'ALEWIFE',  'DAVIS',    'PORTER',    'KENDALL'),
    (5, 2, 'Other Ivy League schools',          'YALE',     'BROWN',    'PENN',      'CORNELL'),
    (5, 3, 'Campus nicknames',                  'BERG',     'PFOHO',    'COOP',      'MAC'),
    (5, 4, 'The John Harvard statue',           'FOOT',     'FRENCH',   'BRONZE',    '1884'),

    -- 6. Presidential Material
    (6, 1, 'River Houses',                      'WINTHROP', 'MATHER',   'ELIOT',     'LOWELL'),
    (6, 2, 'Recent Harvard presidents',         'BACOW',    'FAUST',    'SUMMERS',   'BOK'),
    (6, 3, 'Famous people who left Harvard early', 'GATES', 'ZUCKERBERG', 'DAMON',   'SEEGER'),
    (6, 4, 'Harvard ___',                       'BRIDGE',   'SQUARE',   'YARD',      'STADIUM'),

    -- 7. Down the Road
    (7, 1, 'First-year dorms in the Yard',      'CANADAY',  'MATTHEWS', 'STOUGHTON', 'HOLWORTHY'),
    (7, 2, 'Harvard ___ School',                'LAW',      'BUSINESS', 'DIVINITY',  'MEDICAL'),
    (7, 3, 'Boston-area colleges',              'MIT',      'TUFTS',    'BRANDEIS',  'WELLESLEY'),
    (7, 4, 'Famous course numbers: CS ___, Math ___, Stat ___, Ec ___',
                                                '50',       '55',       '110',       '10'),

    -- 8. Commencement
    (8, 1, 'On the Quad',                       'CABOT',    'CURRIER',  'PFORZHEIMER', 'RADCLIFFE'),
    (8, 2, 'Cambridge streets',                 'BRATTLE',  'GARDEN',   'MOUNT AUBURN', 'PLYMPTON'),
    (8, 3, 'Charles River bridges',             'WEEKS',    'ANDERSON', 'ELIOT',     'LONGFELLOW'),
    (8, 4, 'Harvard Commencement',              'TERCENTENARY', 'SHERIFF', 'LATIN',  'DIPLOMA'),

    -- 9. Across the River
    (9, 1, 'Actors with Harvard degrees',       'PORTMAN',  'LEMMON',   'JONES',     'LITHGOW'),
    (9, 2, 'Harvard in Allston',                'STADIUM',  'HBS',      'SEC',       'BAKER'),
    (9, 3, 'Houses that share a name with a Massachusetts town', 'QUINCY', 'LOWELL', 'WINTHROP', 'ADAMS'),
    (9, 4, 'Harvard ___, away from campus',     'BEETS',    'MARK I',   'SENTENCES', 'ARCHITECTURE'),

    -- 10. The Game
    (10, 1, 'First-year dorms',                 'WIGGLESWORTH', 'HURLBUT', 'MOWER',  'LIONEL'),
    (10, 2, 'Harvard traditions',               'PRIMAL SCREAM', 'YARDFEST', 'HOUSING DAY', 'THE GAME'),
    (10, 3, 'Words on Dexter Gate',             'ENTER',    'GROW',     'WISDOM',    'DEPART'),
    (10, 4, 'All about Yale',                   'ELI',      'SKULL',    'BOOLA',     'NEW HAVEN');
