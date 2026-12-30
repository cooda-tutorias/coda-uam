from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('Tutorias', '0018_tutoria_trayectoria_version'),
    ]

    operations = [
        migrations.AlterField(
            model_name='tutoria',
            name='estado',
            field=models.CharField(
                choices=[
                    ('ACE', 'Aceptada'),
                    ('REJ', 'Rechazada'),
                    ('PEN', 'Pendiente'),
                    ('CAN', 'Cancelada'),
                    ('PRO', 'Propuesta'),
                    ('VEN', 'Vencida'),
                    ('REP', 'Registrada'),
                    ('REA', 'Realizada'),
                    ('INA', 'Inasistencia'),
                ],
                default='PEN',
                max_length=4,
                verbose_name='PEN',
            ),
        ),
    ]