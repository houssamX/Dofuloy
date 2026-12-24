"""Select Npcap interfaces that own the selected character's local addresses."""

from ipaddress import ip_address


def _normalized_addresses(values):
    addresses = set()
    for value in values:
        try:
            address = ip_address(value.split("%", 1)[0])
        except ValueError:
            continue
        if not address.is_unspecified:
            addresses.add(getattr(address, "ipv4_mapped", None) or address)
    return addresses


def capture_interfaces(local_addresses, interfaces):
    """Match observed TCP socket addresses to available capture interfaces."""
    local = _normalized_addresses(local_addresses)
    matched = set()
    selected = []
    if local:
        for interface in interfaces:
            if not interface.is_valid():
                continue
            addresses = _normalized_addresses(
                address for group in interface.ips.values() for address in group
            )
            overlap = local & addresses
            if overlap:
                selected.append(interface)
                matched.update(overlap)
    if selected:
        names = ", ".join(dict.fromkeys(interface.name for interface in selected))
        message = f"Capture interface: {names}."
        if local - matched:
            message += " Some game socket addresses are not visible to Npcap."
        return selected, message
    if local:
        return None, "Using the default interface. Npcap did not expose an interface matching the game socket."
    return None, "Using the default interface. If the game connects through a tunnel, restart capture after character login."
