from machine_interfaces_atf2.InterfaceATF2_Linac import InterfaceATF2_Linac, LINAC_SEQUENCE

# The historical Linac sequence already includes the BT section through MB11T.
BT_SEQUENCE = list(LINAC_SEQUENCE)


class InterfaceATF2_LinacBT(InterfaceATF2_Linac):
    """Linac + BT machine view used by LinacOpt."""

    def get_name(self):
        return 'ATF2_LinacBT' # Beam transport

    def get_vcorrectors_names(self):
        return [string for string in self.corrs if string.lower().startswith(('zv', 'zy'))]
