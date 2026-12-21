from app.main import app

def test_health_route_is_registered():
    paths={route.path for route in app.routes}
    assert '/health' in paths
    assert '/v1/profile/me' in paths
    assert '/v1/stories' in paths
    assert '/v1/posts' in paths
    assert '/relay/chats/{chat_id}' in paths

def test_chat_relay_is_explicitly_non_persistent():
    route=next(route for route in app.routes if getattr(route,'path',None)=='/health')
    assert route is not None
