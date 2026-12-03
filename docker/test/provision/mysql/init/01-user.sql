-- `test_kompass%`: the test database and the copies of it that parallel test
-- workers use (test_kompass_1, test_kompass_2, ...).
GRANT ALL PRIVILEGES ON `test_kompass%`.* TO 'kompass'@'%';
