# Read by the session at sign-in: Raye's own entries for a few system tools
# come before the stock ones. Sourced, so no exit and nothing printed.
raye_entries=/usr/share/raye/base-entries
case ":${XDG_DATA_DIRS:=/usr/local/share:/usr/share}:" in
    *":$raye_entries:"*) ;;
    *) XDG_DATA_DIRS="$raye_entries:$XDG_DATA_DIRS" ;;
esac
export XDG_DATA_DIRS
unset raye_entries
