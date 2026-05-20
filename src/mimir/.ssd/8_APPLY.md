The fix es explícito: añadir los tres atributos derivados en `Config.__post_init__` justo después de `self.state_dir = base`.
