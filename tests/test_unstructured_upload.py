"""Files page upload: each category accepts exactly its own formats, and the
page shows the same format list the server enforces."""
import io

import pytest
from flask_jwt_extended import create_access_token

from app import create_app, db, limiter
from app.models.file_resource import FileResource
from app.models.user import User


@pytest.fixture
def app(tmp_path, monkeypatch):
    app = create_app('testing')
    limiter.enabled = False
    from app.routes import upload_routes
    monkeypatch.setattr(upload_routes, "UPLOAD_FOLDER", str(tmp_path / "uploads"))
    with app.app_context():
        db.create_all()
        yield app
        db.session.remove()
        db.drop_all()
    limiter.enabled = True


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def headers(app):
    user = User(name='pat', email='pat@example.com', password_hash='x', role='admin', status='active')
    db.session.add(user)
    db.session.commit()
    return {'Authorization': f'Bearer {create_access_token(identity=str(user.id))}'}


def _upload(client, headers, file_type, name, content=b'\xff\xd8\xff\xe0 jpeg bytes'):
    return client.post('/api/upload/unstructured', headers=headers, content_type='multipart/form-data',
                       data={'files': [(io.BytesIO(content), name)], 'file_type': file_type})


def test_handwritten_photo_uploads_under_images(client, headers):
    for name in ('Manuf.jpg', 'scan.JPEG', 'note.webp'):
        res = _upload(client, headers, 'images', name)
        assert res.status_code == 200, res.json
    assert all(f.document_code.startswith('IMG-') for f in FileResource.query.all())


def test_file_under_the_wrong_category_is_rejected_with_the_accepted_formats(client, headers):
    res = _upload(client, headers, 'documents', 'Manuf.jpg')

    assert res.status_code == 400
    assert "can't be uploaded under Documents" in res.json['error']
    assert '.pdf' in res.json['error']
    assert FileResource.query.count() == 0


def test_page_lists_the_formats_the_server_accepts(client):
    html = client.get('/unstructured_data').get_data(as_text=True)

    assert '.jpg, .jpeg, .png' in html
    assert 'const FILE_TYPE_EXTENSIONS = {' in html
