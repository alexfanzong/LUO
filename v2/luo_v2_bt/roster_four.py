"""525 five-UID invariants. No RPC transport, wallet or address logging here."""
import re
from .roster import _hotkey, _sub


def require(ok, why):
    if not ok:
        raise ValueError(why)


def validate(s, expected, owner, d_owner):
    """expected[0:4] are pinned separately, [4] and d_owner come from D's registration."""
    require(s["netuid"] == 525 and s["registered"] == 7515279 and s["count"] == 5
            and s["d_block"] == 8651637, "wrong subnet instance or UID 4 registration")
    keys = s["keys"]
    for key in [owner, d_owner, *keys]:
        require(type(key) is str and re.fullmatch("0x[0-9a-f]{64}",key) and int(key,16),
                "missing or malformed public account")
    require(owner != d_owner and owner not in keys and d_owner not in keys, "ambiguous owner")
    require(len(keys)==len(set(keys))==5 and list(expected)==keys and s["primary"]==keys[0]
            and s["owner"]==owner and s["owners"]==[owner]*4+[d_owner], "wrong identity binding")
    require(s["reverse"]==list(range(5)) and all(type(x) is int for x in s["reverse"]),
            "reverse UID mismatch")
    for field, members in (("owned",keys[:4]),("d_owned",keys[4:])):
        actual=s[field]
        require(type(actual) is list and len(actual)==len(set(actual)) and
                set(actual).intersection(keys)==set(members),"owner membership mismatch")


def collect(fetch, expected, owner, d_owner):
    """fetch is bound by the caller to a single finalized hash. Missing rows fail closed."""
    keys=list(expected)
    require(len(keys)==5,"five pinned identities required")
    rows=fetch([_sub("count","SubnetworkN",525), _sub("owner","SubnetOwner",525),
                _sub("primary","SubnetOwnerHotkey",525), _sub("registered","NetworkRegisteredAt",525),
                _sub("d_block","BlockAtRegistration",525,4),
                _sub("owned","OwnedHotkeys",_hotkey(owner)),
                _sub("d_owned","OwnedHotkeys",_hotkey(d_owner))] +
               [_sub(f"k{i}","Keys",525,i) for i in range(5)])
    back=fetch([_sub(f"u{i}","Uids",525,_hotkey(k)) for i,k in enumerate(keys)] +
               [_sub(f"o{i}","Owner",_hotkey(k)) for i,k in enumerate(keys)])
    s=dict(rows,netuid=525,keys=[rows[f"k{i}"] for i in range(5)],
           reverse=[back[f"u{i}"] for i in range(5)],owners=[back[f"o{i}"] for i in range(5)])
    validate(s,keys,owner,d_owner)
    return [_hotkey(k) for k in keys]
