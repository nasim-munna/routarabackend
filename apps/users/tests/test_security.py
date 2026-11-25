"""Security fixes made before launch, so they stay fixed."""

import json
from io import BytesIO

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from PIL import Image
from rest_framework.test import APIClient

from common.roles import Role
from fieldwork.models import Visit
from fieldwork.tests.test_field_api import World, client_for, sync
from users.models import User

pytestmark = pytest.mark.django_db

PASSWORD = "pass-word-1"


def jpeg():
    buffer = BytesIO()
    Image.new("RGB", (4, 4)).save(buffer, "JPEG")
    return buffer.getvalue()


@pytest.mark.parametrize(
    "name, content, content_type",
    [
        ("shop.svg", b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>', "image/svg+xml"),
        ("shop.jpg", b"<html><script>alert(1)</script></html>", "image/jpeg"),
        ("shop.gif", b"GIF89a\x01\x00\x01\x00\x80\x00\x00\x00\x00\x00\xff\xff\xff,\x00\x00\x00\x00\x01\x00\x01\x00\x00\x02\x02D\x01\x00;", "image/gif"),
    ],
)
def test_only_real_photos_are_accepted(name, content, content_type):
    world = World()
    item = world.visit()
    sync(world.rep, visits=[item])
    upload = SimpleUploadedFile(name, content, content_type=content_type)

    response = client_for(world.rep).post(f"/api/v1/field/visits/{item['clientId']}/photo", {"photo": upload}, format="multipart")
    assert response.status_code == 400
    assert not Visit.objects.get(client_id=item["clientId"]).photo


def test_photos_get_a_random_name_in_their_companys_folder():
    world = World()
    item = world.visit()
    sync(world.rep, visits=[item])
    upload = SimpleUploadedFile("my-shop-photo.jpg", jpeg(), content_type="image/jpeg")

    assert client_for(world.rep).post(f"/api/v1/field/visits/{item['clientId']}/photo", {"photo": upload}, format="multipart").status_code == 200
    stored = Visit.objects.get(client_id=item["clientId"]).photo.name
    folder, _, filename = stored.rpartition("/")
    assert folder.startswith(f"visits/{world.rep.company_id}/")
    assert "my-shop-photo" not in filename and len(filename) == len("0" * 32 + ".jpg")


def test_password_guessing_is_stopped():
    User.objects.create_user(email="boss@x.test", password=PASSWORD, role=Role.ADMIN)
    client = APIClient()
    codes = [
        client.post("/api/v1/auth/login", {"email": "boss@x.test", "password": f"guess-{n}"}, format="json").status_code
        for n in range(16)
    ]
    assert codes[:15] == [401] * 15 and codes[15] == 429
    # Even the right password waits until the limit passes.
    assert client.post("/api/v1/auth/login", {"email": "boss@x.test", "password": PASSWORD}, format="json").status_code == 429
    # Other people can still sign in.
    User.objects.create_user(email="other@x.test", password=PASSWORD, role=Role.ADMIN)
    assert client.post("/api/v1/auth/login", {"email": "other@x.test", "password": PASSWORD}, format="json").status_code == 200


def test_reps_dont_see_colleagues_private_details():
    admin = User.objects.create_user(email="boss@x.test", password=PASSWORD, role=Role.ADMIN, nid="1990123456789", address_line="House 1")
    rep = User.objects.create_user(email="rep@x.test", password=PASSWORD, role=Role.EMPLOYEE)

    contacts = json.loads(client_for(rep).get("/api/v1/user/others").content)["data"]["results"]
    boss = next(person for person in contacts if person["id"] == admin.id)
    assert boss["firstName"] is not None or "firstName" in boss
    assert "nid" not in boss and "addressLine" not in boss and "dateOfBirth" not in boss

    # Admins, who manage people, still see the full record.
    full = json.loads(client_for(admin).get("/api/v1/user/others").content)["data"]["results"]
    assert next(person for person in full if person["id"] == rep.id).keys() >= {"nid", "addressLine"}

    started = client_for(rep).post(f"/api/v1/conversation/start/{admin.id}")
    chats = json.loads(client_for(rep).get("/api/v1/conversation").content)["data"]["results"]
    assert started.status_code in (200, 201) and "nid" not in chats[0]["otherParticipant"]


def test_django_admin_site_is_off_on_servers():
    assert APIClient().get("/admin/login/").status_code == 404
