"""Celery tenant context (09-tenancy §6.5): every task classified; tenant tasks carry and restore the tenant."""

from celery import shared_task
from django.test import RequestFactory, SimpleTestCase, override_settings

from care.tenancy import task_context as tc
from config.celery_app import app


@shared_task(name="sraisth.test.tenant_probe")
def tenant_probe():
    return tc.current_tenant.get()


@shared_task(name="sraisth.test.system_probe")
def system_probe():
    return tc.current_tenant.get()


class Superuser:
    is_authenticated = True
    is_superuser = True


class TaskClassificationTests(SimpleTestCase):
    def test_every_task_is_classified(self):
        app.loader.import_default_modules()
        tasks = {n for n in app.tasks if not n.startswith(("celery.", "sraisth.test."))}
        missing = sorted(tasks - tc.SYSTEM_TASKS - tc.TENANT_TASKS)
        self.assertEqual(
            missing, [], "classify in care/tenancy/task_context.py (system or tenant)"
        )
        self.assertFalse(tc.SYSTEM_TASKS & tc.TENANT_TASKS)

    def test_tasks_use_the_tenant_base_class(self):
        self.assertIsInstance(tenant_probe, tc.TenantTask)


@override_settings(TENANT_MODE=True)
class TaskTenantModeTests(SimpleTestCase):
    def setUp(self):
        tc.SYSTEM_TASKS.add("sraisth.test.system_probe")

    def tearDown(self):
        tc.SYSTEM_TASKS.discard("sraisth.test.system_probe")

    def test_tenant_from_header_is_restored_in_the_task(self):
        self.assertEqual(tenant_probe.apply_async(headers={tc.HEADER: 7}).get(), 7)
        self.assertIsNone(tc.current_tenant.get())  # reset after the task

    def test_no_tenant_raises_at_publish(self):
        with self.assertRaisesMessage(RuntimeError, "without a tenant"):
            tenant_probe.delay()

    def test_task_inside_a_task_inherits_the_tenant(self):
        token = tc.current_tenant.set(9)
        try:
            self.assertEqual(tenant_probe.delay().get(), 9)
        finally:
            tc.current_tenant.reset(token)

    def test_superuser_request_publishes_as_system(self):
        request = RequestFactory().get("/")
        request.user = Superuser()
        token = tc.current_request.set(request)
        try:
            self.assertEqual(tenant_probe.delay().get(), tc.SYSTEM)
        finally:
            tc.current_request.reset(token)

    def test_system_task_needs_no_tenant(self):
        self.assertEqual(system_probe.delay().get(), tc.SYSTEM)


@override_settings(TENANT_MODE=False)
class TaskTenantModeOffTests(SimpleTestCase):
    def test_upstream_behaviour_unchanged(self):
        self.assertIsNone(tenant_probe.delay().get())
