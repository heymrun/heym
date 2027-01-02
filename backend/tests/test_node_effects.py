"""Which workflow steps act outside the run, and may therefore not run twice."""

import unittest

from app.services.node_effects import CLASSIFIED_NODES, may_have_acted, step_acts
from app.services.node_execution.registry import _HANDLER_MODULES


def _node(node_type: str, **data: object) -> dict:
    return {"id": "n", "type": node_type, "data": data}


class NodeEffectsTests(unittest.TestCase):
    def test_every_node_type_is_classified(self) -> None:
        self.assertEqual(set(_HANDLER_MODULES) - CLASSIFIED_NODES, set())

    def test_an_unknown_type_counts_as_acting(self) -> None:
        self.assertTrue(step_acts(_node("somethingNew")))
        self.assertTrue(step_acts({"id": "n"}))

    def test_messages_and_writes_act(self) -> None:
        for node in (
            _node("sendEmail"),
            _node("gmailSend"),
            _node("telegram"),
            _node("slack"),
            _node("slack", slackOperation="replyInThread"),
            _node("googleSheets", gsOperation="appendRows"),
            _node("github", githubOperation="createIssue"),
            _node("github", githubOperation="lockIssue"),
            _node("dataTable", dataTableOperation="insert"),
            _node("s3", s3Operation="putObject"),
            _node("rabbitmq", rabbitmqOperation="send"),
            _node("execute"),
            _node("mcpCall"),
            _node("notion", notionOperation="restorePage"),
            _node("drive", driveOperation="downloadUrl"),
            _node("variable", isGlobal=True),
            _node("code", codeAllowNetwork=True),
        ):
            with self.subTest(node=node):
                self.assertTrue(step_acts(node))

    def test_reads_and_computing_do_not_act(self) -> None:
        for node in (
            _node("textInput"),
            _node("llm"),
            _node("crawler"),
            _node("slack", slackOperation="getMessages"),
            _node("slack", slackOperation="findUser"),
            _node("googleSheets", gsOperation="readRange"),
            _node("drive", driveOperation="get"),
            _node("github", githubOperation="listIssues"),
            _node("googleMeet"),
            _node("jira", jiraOperation="searchIssues"),
            _node("supabase", supabaseOperation="select"),
            _node("redis", redisOperation="hasKey"),
            _node("variable"),
            _node("code"),
        ):
            with self.subTest(node=node):
                self.assertFalse(step_acts(node))

    def test_a_query_acts_when_its_sql_writes(self) -> None:
        for sql, acts in (
            (" select * from t", False),
            ("SELECT 1;", False),
            ("SELECT * FROM log WHERE kind = 'delete'", False),
            ("WITH x AS (SELECT 1) SELECT * FROM x", False),
            ("DELETE FROM t WHERE true", True),
            ("SELECT 1; DELETE FROM t WHERE true", True),
            ("WITH x AS (SELECT 1)\nINSERT INTO t SELECT * FROM x", True),
            ("$start.body.sql", True),
        ):
            with self.subTest(sql=sql):
                node = _node("bigquery", bqOperation="query", bqQuery=sql)
                self.assertEqual(step_acts(node), acts)
        self.assertTrue(step_acts(_node("clickhouse", clickhouseOperation="query")))

    def test_an_http_call_acts_when_it_sends_something(self) -> None:
        reads = (
            "curl https://a.test",
            "curl -X GET https://a.test",
            "curl -G -d q=1 https://a.test",
            "curl -X HEAD https://a.test",
            "curl -sSL 'https://a.test/posts/1?sort=created'",
            'curl https://a.test/$start.text.replace("-d ", "")',
        )
        writes = (
            "curl -X POST https://a.test",
            "curl -XDELETE https://a.test",
            "curl https://a.test -d '{\"a\": 1}'",
            "curl https://a.test --data-raw x",
            "curl https://a.test --json '{}'",
            "curl -F file=@x https://a.test",
            "curl -sXPOST https://a.test",
            "curl -sX POST https://a.test",
            "curl -sSd a=1 https://a.test",
            "curl -X GET -X POST https://a.test",
            "curl 'https://api.telegram.org/bot1/sendMessage?chat_id=1&text=hi'",
            "curl https://slack.com/api/chat.postMessage?text=hi",
            "curl https://a.test/webhook/abc",
            "curl -X $start.body.method https://a.test",
            "curl 'https://a.test",
        )
        for curl in reads:
            with self.subTest(curl=curl):
                self.assertFalse(step_acts(_node("http", curl=curl)))
        for curl in writes:
            with self.subTest(curl=curl):
                self.assertTrue(step_acts(_node("http", curl=curl)))

    def test_an_agent_acts_when_it_has_tools(self) -> None:
        self.assertFalse(step_acts(_node("agent", tools=[], mcpConnections=[])))
        self.assertTrue(step_acts(_node("agent", mcpConnections=[{"id": "m"}])))
        self.assertTrue(step_acts(_node("agent", subAgentLabels=["mailer"])))
        self.assertTrue(step_acts(_node("agent"), has_node_tools=True))

    def test_a_browser_step_acts_when_it_clicks_or_types(self) -> None:
        read = [{"action": "navigate"}, {"action": "getVisibleTextOnPage"}]
        self.assertFalse(step_acts(_node("playwright", playwrightSteps=read)))
        self.assertTrue(
            step_acts(_node("playwright", playwrightSteps=[*read, {"action": "click"}]))
        )
        self.assertFalse(
            step_acts(
                _node("playwright", playwrightSteps=[*read, {"action": "click", "disabled": True}])
            )
        )
        self.assertTrue(step_acts(_node("playwright", playwrightMode="code", playwrightSteps=[])))

    def test_a_failure_that_may_have_come_after_the_job(self) -> None:
        for node_type, error, unclear in (
            ("slack", "channel_not_found", False),
            ("sendEmail", "(535, b'Authentication failed')", False),
            ("sendEmail", "Connection unexpectedly closed", True),
            ("http", "The read operation timed out", True),
            ("telegram", "ReadTimeout", True),
            ("agent", "Invalid model", True),
            ("playwright", "No element matches #send", True),
        ):
            with self.subTest(node_type=node_type, error=error):
                self.assertEqual(may_have_acted(node_type, error), unclear)


if __name__ == "__main__":
    unittest.main()
