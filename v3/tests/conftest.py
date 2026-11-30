def pytest_addoption(parser):
    parser.addoption("--all", action="store_true", default=False, help="проверить все сохранённые снимки")
