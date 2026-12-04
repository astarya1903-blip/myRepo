from novaops import identity


def test_manager_is_derived_from_manager_id_not_user_group(conn):
    # E018 is UG_REGULAR yet manages E001, E003, E010.
    assert identity.is_manager(conn, "E018") is True
    assert identity.is_manager(conn, "E013") is True  # COO
    assert identity.is_manager(conn, "E001") is False
    assert identity.is_manager(conn, "E010") is False


def test_audiences(conn):
    assert identity.audiences_for(conn, "E018") == {"all", "manager"}
    assert identity.audiences_for(conn, "E001") == {"all"}
    assert identity.audiences_for(conn, "E999") == {"all"}  # unknown caller: fail closed
