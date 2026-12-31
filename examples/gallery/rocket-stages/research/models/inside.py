"""The whole rocket with its tanks in it, for the X-ray."""
import saturn

rocket = saturn.node("rocket")
saturn.first(rocket, tanks=True)
saturn.upper(rocket, tanks=True)
